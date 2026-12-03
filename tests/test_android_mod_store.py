"""Synthetic production catalog/options/recovery and launch preflight tests with a native test double."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / 'games/totk/android/java/com/aure/totk/setup'
PROBE = r'''package com.aure.totk.setup;
import java.io.*; import java.nio.file.*; import java.nio.*; import java.util.*;
public class ModStoreProbe {
 static void require(boolean yes, String why) { if (!yes) throw new AssertionError(why); }
 static class Api implements ModStore.Native {
   boolean accept=true; int prepared;
   public Map<String,Object> preflight(File game, File plan) throws IOException { require(plan.isFile(), "no candidate"); return ModFiles.map("ok",accept,"errors",new ArrayList<>(),"safety","ok"); }
   public Map<String,Object> inspect(File game, File patch) { return ModFiles.map("format","ips","buildId","a".repeat(64),"matchesGame",true,"records",1L,"intervals",List.of(List.of(256L,4L)),"errors",new ArrayList<>()); }
   public void prepare(File game, ModFiles.Cancel c, ModFiles.Progress p) { prepared++; }
 }
 static final ModFiles.Progress progress=(p,b,f,d)->{};
 static void base(File game) throws Exception {
   File dir=new File(game,"extracted/v143/romfs"); dir.mkdirs(); Files.write(new File(dir,"romfs.bin").toPath(),new byte[]{4,5,6,7});
   byte[] path="Pack/original\0".getBytes(java.nio.charset.StandardCharsets.UTF_8);
   ByteBuffer index=ByteBuffer.allocate(48+path.length).order(ByteOrder.LITTLE_ENDIAN);
   index.put("TOTKRFS1".getBytes()).putLong(1).putLong(48).putLong(0).putLong(4).putInt(0).putInt(path.length).put(path);
   Files.write(new File(dir,"runtime-index.bin").toPath(),index.array());
 }
 static ModPackage pack(ModStore store, String name, String[][] entries) throws Exception {
   ModFiles.Cancel cancel=new ModFiles.Cancel(); ModImport.Session s=new ModImport.Session(store.root,name,cancel,progress);
   for(String[] e:entries) s.add(e[0],new ByteArrayInputStream(e[1].getBytes()));
   ModPackage p=ModPackage.discover(s,store); p.reviewed=true; return p;
 }
 static ModStore.Mod install(ModStore store,String name) throws Exception {
   try(ModPackage p=pack(store,name,new String[][]{{"romfs/Pack/original","replacement"},{"romfs/added","new"}})) { p.install(new ModFiles.Cancel(),progress,false); return p.candidates.get(0).mod; }
 }
 public static void main(String[] args) throws Exception {
   File game=new File(args[1]); base(game); Api api=new Api(); ModStore store=new ModStore(game,api);
   switch(args[0]) {
    case "catalog": {
      ModStore.Mod one=install(store,"same"),two=install(store,"same"); List<ModStore.Mod> all=store.load(); require(all.size()==2&&!one.id.equals(two.id),"display names became IDs");
      String plan=store.plan(all,false); require(plan.indexOf(one.id)<plan.indexOf(two.id),"import order");
      String manifest=Files.readString(new File(store.root,one.id+"/base/romfs/manifest.tsv").toPath());
      require(manifest.contains(ModFiles.hex(ModFiles.digest().digest(new byte[]{4,5,6,7})))&&manifest.contains("\t-\n"),"original/addition hashes");
      Collections.reverse(all); store.save(all); require(store.load().get(0).id.equals(two.id),"reorder not persisted");
      ModStore.Mod draft=store.load().get(0).copy(); draft.data.put("enabled",false); require(store.load().get(0).enabled(),"draft leaked");
      all=store.load(); all.set(0,draft); store.save(all); require(!store.load().get(0).enabled(),"toggle lost");
      require(store.delete(store.load().get(0)),"delete failed"); require(store.load().size()==1,"delete remains active"); break;
    }
    case "journal": {
      ModStore.Mod mod=install(store,"journal"); mod.data.put("name","after crash");
      File journal=new File(store.root,".transaction.json"); ModFiles.atomic(journal,ModFiles.json(ModFiles.map("schema",1L,"committed",true,"records",List.of(mod.data),"installs",new ArrayList<>())));
      store.recover(); require(store.load().get(0).name().equals("after crash")&&!journal.exists(),"committed journal not finished");
      mod.data.put("name","uncommitted"); ModFiles.atomic(journal,ModFiles.json(ModFiles.map("committed",false,"records",List.of(mod.data),"installs",new ArrayList<>())));
      File staging=new File(store.root,".installing-unfinished"); staging.mkdirs(); Files.writeString(new File(staging,"data").toPath(),"half"); store.recover();
      require(store.load().get(0).name().equals("after crash")&&!staging.exists(),"uncommitted state survived");
      File dir=new File(store.root,mod.id), tomb=new File(store.root,".deleting-"+mod.id); ModFiles.move(dir,tomb); store.recover(); require(store.load().isEmpty()&&!tomb.exists(),"delete resurrected"); break;
    }
    case "options": {
      try(ModPackage p=pack(store,"options",new String[][]{{"romfs/base","base"},{"options/g/info.json","{\"Type\":3,\"Name\":\"Group\",\"Priority\":7}"},{"options/g/a/info.json","{\"Name\":\"A\",\"Priority\":2,\"IsDefaultSelected\":true}"},{"options/g/a/romfs/shared","A"},{"options/g/b/romfs/shared","B"}})) {
        p.prepare(new ModFiles.Cancel(),progress); ModStore.Mod mod=p.candidates.get(0).mod; require(mod.roots().get(0).startsWith("options/"),"option not before base");
        ModStore.Mod draft=mod.copy(); Map<String,Object> group=ModFiles.object(draft.groups().get(0)); ModFiles.object(draft.data.get("chosenOptions")).put((String)group.get("id"),new ArrayList<>());
        try { draft.roots(); throw new AssertionError("required accepted empty"); } catch(ModFiles.Invalid expected) { require(expected.code.equals("options_required"),"wrong cardinality error"); }
        draft.defaults(); require(draft.roots().equals(mod.roots()),"defaults lost"); p.install(new ModFiles.Cancel(),progress,false);
        require(store.load().get(0).roots().equals(mod.roots()),"option metadata roundtrip");
      } break;
    }
    case "priority": {
      try(ModPackage p=pack(store,"priority",new String[][]{{"romfs/base","base"},{"options/g/info.json","{\"Type\":0}"},{"options/g/a/info.json","{\"Priority\":2,\"IsDefaultSelected\":true}"},{"options/g/a/romfs/file","A"},{"options/g/b/info.json","{\"Priority\":10,\"IsDefaultSelected\":true}"},{"options/g/b/romfs/file","B"}})) {
        p.prepare(new ModFiles.Cancel(),progress); ModStore.Mod mod=p.candidates.get(0).mod; Map<String,Object> group=ModFiles.object(mod.groups().get(0)); Map<String,Object> b=ModFiles.object(ModFiles.list(group.get("options")).get(1)); require(mod.roots().get(0).equals(b.get("root")),"numeric priority inverted");
      } break;
    }
    case "refusals": {
      try { pack(store,"dependencies",new String[][]{{"options/g/info.json","{\"Type\":2,\"Dependencies\":[1]}"},{"options/g/a/romfs/file","A"}}); throw new AssertionError("dependency accepted"); } catch(ModFiles.Invalid expected) { require(expected.code.equals("unsupported_options"),"dependency error"); }
      try { pack(store,"wrong title",new String[][]{{"contents/0000000000000000/romfs/file","A"}}); throw new AssertionError("wrong title accepted"); } catch(ModFiles.Invalid expected) { require(expected.code.equals("wrong_title"),"title error"); }
      try(ModPackage p=pack(store,"bad manifest",new String[][]{{"romfs/file","A"},{"romfs/manifest.tsv","file\t1\t"+"0".repeat(64)+"\t-\n"}})) {
        try { p.prepare(new ModFiles.Cancel(),progress); throw new AssertionError("bad manifest accepted"); } catch(ModFiles.Invalid expected) { require(expected.code.equals("manifest"),"manifest fallback"); }
      } break;
    }
    case "variants": {
      try(ModPackage p=pack(store,"variants",new String[][]{{"A/romfs/file","A"},{"B/romfs/file","B"}})) {
        require(p.ambiguous&&p.candidates.size()==2,"generic siblings guessed"); p.asVariants(); p.prepare(new ModFiles.Cancel(),progress); require(p.candidates.size()==1&&p.candidates.get(0).mod.groups().size()==1,"variants not adapted");
        try { p.candidates.get(0).mod.roots(); throw new AssertionError("variant chosen silently"); } catch(ModFiles.Invalid expected) {}
      }
      try(ModPackage p=pack(store,"collection",new String[][]{{"load/0100F2C0115B6000/A/romfs/file","A"},{"load/0100F2C0115B6000/B/romfs/file","B"}})) { require(!p.ambiguous&&p.candidates.size()==2,"collection flattened"); } break;
    }
    case "launch": {
      install(store,"launch"); File files=new File(game,"private"); files.mkdirs(); int[] starts={0};
      ModLaunch.start(files,store,false,new ModFiles.Cancel(),progress,()->{},1,42,()-> {
        require(new File(store.root,"active.txt").isFile(),"start raced publication");
        require(new File(files,"mods-boot-in-progress").isFile(),"start raced crash marker"); starts[0]++;
      });
      require(starts[0]==1&&ModLaunch.interrupted(files),"boot interruption not recorded");
      Files.writeString(new File(files,"mods-boot-ok").toPath(),"TOTKMODS1\t"+"0".repeat(64)+"\n"); require(ModLaunch.interrupted(files),"unrelated ready signal cleared marker");
      String revision=Files.readAllLines(new File(files,"mods-boot-in-progress").toPath()).get(0).split("\t")[3];
      Files.writeString(new File(files,"mods-boot-ok").toPath(),"TOTKMODS1\t"+revision+"\n"); require(!ModLaunch.interrupted(files),"ready signal ignored");
      require(!ModLaunch.pending(files,store,store.load()),"launched revision still pending");
      api.accept=false;
      try { ModLaunch.start(files,store,false,new ModFiles.Cancel(),progress,()->{},2,42,()->starts[0]++); throw new AssertionError("failed preflight launched"); } catch(ModFiles.Invalid expected) {}
      require(starts[0]==1,"stale plan started");
      try { ModLaunch.locked(files,()-> { throw new IOException("pending start"); },()-> { throw new AssertionError("locked mutation ran"); }); throw new AssertionError("gate ignored"); } catch(IOException expected) {}
      api.accept=true; ModLaunch.start(files,store,true,new ModFiles.Cancel(),progress,()->{},3,42,()->starts[0]++);
      require(starts[0]==2&&!new File(files,"mods-boot-in-progress").exists()&&store.load().get(0).enabled(),"vanilla changed persistent selection");
      break;
    }
    case "preflight": {
      install(store,"launch"); store.publish(false,new ModFiles.Cancel(),progress); String old=Files.readString(new File(store.root,"active.txt").toPath()); api.accept=false;
      try { store.publish(false,new ModFiles.Cancel(),progress); throw new AssertionError("preflight ignored"); } catch(ModFiles.Invalid expected) {}
      require(Files.readString(new File(store.root,"active.txt").toPath()).equals(old),"failed candidate replaced active");
      api.accept=true; String desired=ModFiles.json(store.load().get(0).data); store.publish(true,new ModFiles.Cancel(),progress);
      require(Files.readAllLines(new File(store.root,"active.txt").toPath()).size()==1,"vanilla has payload"); require(ModFiles.json(store.load().get(0).data).equals(desired),"vanilla changed settings"); break;
    }
    case "migration": {
      File legacy=new File(store.root,"romfs"); legacy.mkdirs(); Files.writeString(new File(legacy,"added").toPath(),"legacy");
      Files.writeString(new File(store.root,"readme.txt").toPath(),"attachment");
      store.migrate(new ModFiles.Cancel(),progress); require(!store.legacy()&&store.load().size()==1,"nested legacy not migrated");
      require(Files.readString(new File(store.root,store.load().get(0).id+"/base/romfs/added").toPath()).equals("legacy"),"legacy bytes lost");
      require(Arrays.stream(store.root.getParentFile().listFiles()).anyMatch(f->f.getName().startsWith("legacy-attachments-")&&new File(f,"readme.txt").isFile()),"unrelated attachment lost");
      File flat=new File(game,"flat"); base(flat); ModStore fs=new ModStore(flat,api); fs.root.mkdirs();
      Files.writeString(new File(fs.root,"added").toPath(),"flat");
      Files.writeString(new File(fs.root,"manifest.tsv").toPath(),"added\t4\t"+ModFiles.sha("flat")+"\t-\n");
      fs.migrate(new ModFiles.Cancel(),progress); require(fs.load().size()==1&&!fs.legacy(),"flat legacy migration");
      File remaining=new File(fs.root,"romfs"); remaining.mkdirs(); Files.writeString(new File(remaining,"another").toPath(),"mixed");
      fs.migrate(new ModFiles.Cancel(),progress); require(fs.load().size()==2,"mixed legacy shadowed managed records"); break;
    }
    case "replace": {
      ModStore.Mod old=install(store,"old");
      try(ModPackage p=pack(store,"replacement",new String[][]{{"romfs/new","replacement"}})) {
        p.replace(old); p.install(new ModFiles.Cancel(),progress,false);
      }
      require(store.load().size()==1&&store.load().get(0).id.equals(old.id),"replace changed stable ID");
      require(!new File(store.root,old.id+"/base/romfs/added").exists()&&new File(store.root,old.id+"/base/romfs/new").isFile(),"replace mixed old payload");
      store.recover(); require(store.load().size()==1,"replacement recovery lost mod"); break;
    }
    case "quarantine": {
      ModStore.Mod mod=install(store,"broken"); Files.writeString(new File(store.root,mod.id+"/mod.json").toPath(),"{broken"); require(!store.load().get(0).error.isEmpty(),"corrupt catalog hidden");
      try { store.plan(store.load(),false); throw new AssertionError("corrupt active"); } catch(ModFiles.Invalid expected) {}
      require(store.plan(Collections.emptyList(),true).split("\n").length==1,"vanilla blocked"); break;
    }
   }
   System.out.println("passed "+args[0]);
 }
}'''


class ModStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('javac'):
            raise unittest.SkipTest('host JDK required')
        cls.temp = tempfile.TemporaryDirectory(prefix='mod-store-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        probe = cls.work / 'ModStoreProbe.java'; probe.write_text(PROBE)
        cls.classes = cls.work / 'classes'
        subprocess.run(['javac', '--release', '17', '-d', str(cls.classes), str(probe),
                        *map(str, (JAVA / p for p in ('ModImport.java', 'ModFiles.java', 'ModStore.java', 'ModPackage.java', 'ModBaseImage.java', 'ModLaunch.java', 'SaveManager.java', 'Settings.java', 'GameLock.java')))],
                       check=True, text=True, timeout=30)

    def test_catalog_options_recovery_and_launch(self):
        for mode in ('catalog', 'journal', 'options', 'priority', 'refusals', 'variants', 'preflight', 'quarantine', 'migration', 'replace', 'launch'):
            with self.subTest(mode=mode):
                case = tempfile.mkdtemp(dir=self.work)
                result = subprocess.run(['java', '-cp', str(self.classes), 'com.aure.totk.setup.ModStoreProbe', mode, case],
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('passed ' + mode, result.stdout)


if __name__ == '__main__':
    unittest.main()
