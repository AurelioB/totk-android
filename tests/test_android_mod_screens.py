"""Execute the production mod screen controller using SDK-only view/host contract doubles."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from test_android_mod_store import PROBE as STORE_PROBE, JAVA

STUBS = {
'android/view/View.java': r'''package android.view;
import android.view.accessibility.AccessibilityNodeInfo;
public class View {
 public static final int IMPORTANT_FOR_ACCESSIBILITY_NO=2; public Object tag; public int minimum; public CharSequence description,state; public boolean focusable; public AccessibilityDelegate accessibility; private OnClickListener click;
 public interface OnClickListener{void onClick(View v);} public static class AccessibilityDelegate { public void onInitializeAccessibilityNodeInfo(View v,AccessibilityNodeInfo i){} }
 public void setTag(Object t){tag=t;} public Object getTag(){return tag;} public void setOnClickListener(OnClickListener l){click=l;}
 public boolean performClick(){if(click!=null)click.onClick(this);return click!=null;} public void setFocusable(boolean v){focusable=v;} public boolean isFocusable(){return focusable;}
 public void setClickable(boolean v){} public void setImportantForAccessibility(int i){} public void setContentDescription(CharSequence s){description=s;}
 public void setAccessibilityDelegate(AccessibilityDelegate d){accessibility=d;} public void setStateDescription(CharSequence s){state=s;}
 public void setMinimumHeight(int n){minimum=n;} public int getPaddingLeft(){return 0;} public int getPaddingRight(){return 0;} public void setPadding(int a,int b,int c,int d){}
 public boolean post(Runnable r){r.run();return true;}
}''',
'android/view/accessibility/AccessibilityNodeInfo.java': '''package android.view.accessibility; public class AccessibilityNodeInfo {public boolean checkable,checked;public String role;public void setClassName(CharSequence s){role=s.toString();}public void setCheckable(boolean b){checkable=b;}public void setChecked(boolean b){checked=b;}}''',
'android/app/Activity.java': '''package android.app; import java.io.File; public class Activity {public File files;public File getFilesDir(){return files;}public void runOnUiThread(Runnable r){r.run();}public <T>T getSystemService(Class<T> c){return null;}public android.content.res.Resources getResources(){return new android.content.res.Resources();}}''',
'android/content/res/Resources.java': '''package android.content.res; public class Resources {public android.util.DisplayMetrics getDisplayMetrics(){return new android.util.DisplayMetrics();}}''',
'android/util/DisplayMetrics.java': '''package android.util; public class DisplayMetrics {public float density=3;}''',
'android/content/ClipData.java': '''package android.content; public class ClipData {public static ClipData newPlainText(String a,String b){return new ClipData();}}''',
'android/content/ClipboardManager.java': '''package android.content; public class ClipboardManager {public void setPrimaryClip(ClipData d){}}''',
'android/net/Uri.java': '''package android.net; public class Uri {}''',
'android/text/Editable.java': '''package android.text; public interface Editable extends CharSequence {}''',
'android/text/TextWatcher.java': '''package android.text; public interface TextWatcher {void beforeTextChanged(CharSequence s,int a,int b,int c);void onTextChanged(CharSequence s,int a,int b,int c);void afterTextChanged(Editable e);}''',
'android/widget/TextView.java': '''package android.widget; public class TextView extends android.view.View {public CharSequence text="";public boolean singleLine=true;public TextView(Object c){}public void setText(CharSequence s){text=s;}public CharSequence getText(){return text;}public void setSingleLine(boolean b){singleLine=b;}public void setEllipsize(Object o){}public void setTextColor(int c){}public void setTextSize(float n){}public void setHint(String s){}}''',
'android/widget/EditText.java': '''package android.widget; public class EditText extends TextView {public EditText(Object c){super(c);}public void addTextChangedListener(android.text.TextWatcher w){}}''',
'android/widget/LinearLayout.java': '''package android.widget; import java.util.*; public class LinearLayout extends android.view.View {public final List<android.view.View> children=new ArrayList<>();public LinearLayout(Object c){}public static class LayoutParams {public LayoutParams(int a,int b){}public LayoutParams(int a,int b,int c){}}public void addView(android.view.View v){children.add(v);}public void addView(android.view.View v,Object p){children.add(v);}public int getChildCount(){return children.size();}public android.view.View getChildAt(int i){return children.get(i);}}''',
'android/widget/ScrollView.java': '''package android.widget; public class ScrollView extends LinearLayout {int y;public ScrollView(Object c){super(c);}public void setFillViewport(boolean b){}public void setVerticalScrollBarEnabled(boolean b){}public int getScrollY(){return y;}public void scrollTo(int x,int y){this.y=y;}}''',
'ViewContracts.java': r'''package com.aure.totk.setup;
import android.app.Activity;import android.net.Uri;import android.view.View;import android.widget.*;import java.io.*;import java.util.*;
class Theme {static final int TEXT=1,TEXT2=2,TEXT3=3,WARN=4,AMBER=5,ZONAI=6;static int u(float n){return (int)n;}static TextView paragraph(Activity a,String s,int size,int color){TextView v=new TextView(a);v.setText(s);return v;}}
class Widgets {
 static LinearLayout column(Activity a){return new LinearLayout(a);}static Object margins(Object o,int a,int b,int c,int d){return o;}static Object size(int a,int b){return new Object();}static Object rowParams(int a,int b){return new Object();}
 static class Board extends LinearLayout {Board(Activity a){super(a);} <T extends View>T put(T v,int a,int b,int c,int d){addView(v);return v;}}
 static class Panel extends LinearLayout {Panel(Activity a,boolean b,int x,int y){super(a);}}
 static class Row extends LinearLayout {final TextView label,hint;Row(Activity a,String l,String h,int x,int y){super(a);setFocusable(true);label=new TextView(a);label.setText(l);hint=new TextView(a);hint.setText(h);addView(label);addView(hint);}void value(View v){addView(v);}void labelColor(int c){}}
 static class Toggle extends View {Toggle(Activity a){}void set(boolean b){}}
}
class StorageLocation {static File game;static File gameDir(Activity a){return game;}}
class ModNative extends ModStoreProbe.Api { ModNative(Object... context) {} }
class ModManager {
 static boolean busy,ok=true;static long generation,bytes;static int files,deletes,cancels;static String phase="",detail="",message="",focusedId="";static ModPackage preview;
 static List<ModStore.Mod> catalog=new ArrayList<>();static Map<String,Object> diagnostics=new HashMap<>();static ModStore.Mod saved;static List<String> ordered;
 interface Task{void run(ModStore s,ModFiles.Cancel c,ModFiles.Progress p)throws IOException;}
 static boolean pending(){return busy||preview!=null;}static void load(Activity a){}static void cancel(){cancels++;}static void discard(Activity a){preview=null;}static void importSource(Activity a,Uri u,boolean t){}
 static void prepare(Activity a){}static void install(Activity a,boolean b){}static void save(Activity a,ModStore.Mod m){saved=m;busy=true;}static void order(Activity a,List<String> ids){ordered=ids;busy=true;}
 static void delete(Activity a,ModStore.Mod m){deletes++;}static void conflicts(Activity a){}static void migrate(Activity a){}static void run(Activity a,String s,boolean b,Uri u,Task t){}
}
'''
}
PROBE = r'''package com.aure.totk.setup;
import android.app.Activity;import android.view.View;import android.view.accessibility.AccessibilityNodeInfo;import android.widget.*;import java.io.*;import java.util.*;
public class ModScreensProbe {
 static void require(boolean yes,String why){if(!yes)throw new AssertionError(why);}
 static class Host implements ModScreens.Host {
  final Activity activity=new Activity();ModScreens.Page page=ModScreens.Page.LIST;Object[][] choices;String message="";boolean allowed=true;Runnable retry;int plays,picks;boolean vanilla;
  public Activity activity(){return activity;}public void page(ModScreens.Page p){page=p;}public void refresh(){}public void message(String s){message=s;}public void choice(String t,String b,Object[]... rows){choices=rows;}
  public boolean mutate(Runnable r){if(!allowed)retry=r;return allowed;}public void gate(View v,Runnable r){}public boolean editable(){return allowed;}public void pick(boolean t){picks++;}public void play(boolean v){plays++;vanilla=v;}public void saves(){}public void safetyInputs(){}
  void choose(String tag){for(Object[] c:choices)if(c[0].equals(tag)){((Runnable)c[4]).run();return;}throw new AssertionError("missing choice "+tag);}
 }
 static Widgets.Board draw(ModScreens s,Host h){Widgets.Board b=new Widgets.Board(h.activity);s.draw(b,h.page);return b;}
 static View find(View v,String tag){if(tag.equals(v.getTag()))return v;if(v instanceof LinearLayout)for(View c:((LinearLayout)v).children){View f=find(c,tag);if(f!=null)return f;}return null;}
 static void click(ModScreens s,Host h,String tag){View v=find(draw(s,h),tag);require(v!=null,"missing row "+tag);v.performClick();}
 static List<String> texts(View v){List<String> s=new ArrayList<>();if(v instanceof TextView)s.add(((TextView)v).getText().toString());if(v instanceof LinearLayout)for(View c:((LinearLayout)v).children)s.addAll(texts(c));return s;}
 public static void main(String[] args)throws Exception {
  File game=new File(args[1]);ModStoreProbe.base(game);StorageLocation.game=game;ModStore store=new ModStore(game,new ModStoreProbe.Api());ModStore.Mod mod;
  try(ModPackage p=ModStoreProbe.pack(store,"choices",new String[][]{{"romfs/base","base"},{"options/g/info.json","{\"Type\":3}"},{"options/g/a/info.json","{\"IsDefaultSelected\":true}"},{"options/g/a/romfs/shared","A"},{"options/g/b/romfs/shared","B"}})){p.install(new ModFiles.Cancel(),ModStoreProbe.progress,false);mod=p.candidates.get(0).mod;}
  ModStore.Mod second=ModStoreProbe.install(store,"second");ModManager.catalog=store.load();Host h=new Host();h.activity.files=new File(game,"private");h.activity.files.mkdirs();ModScreens screen=new ModScreens(h);
  Map<String,Object> group=ModFiles.object(mod.groups().get(0));List<Object> options=ModFiles.list(group.get("options"));String gid=(String)group.get("id"),a=(String)ModFiles.object(options.get(0)).get("id"),b=(String)ModFiles.object(options.get(1)).get("id");
  try {
   if(args[0].equals("order")){
    click(screen,h,"mods:order");click(screen,h,"order:"+second.id);h.choose("mods:up:"+second.id);click(screen,h,"mods:order:save");require(ModManager.ordered.get(0).equals(second.id),"controller did not save reorder");require(store.load().get(0).id.equals(mod.id),"draft reordered persisted state before worker");
   }else if(args[0].equals("order-cancel")){
    click(screen,h,"mods:order");click(screen,h,"order:"+second.id);h.choose("mods:up:"+second.id);click(screen,h,"mods:order:cancel");require(ModManager.ordered==null&&store.load().get(0).id.equals(mod.id),"order cancel leaked");
   }else if(args[0].equals("list-controls")){
    Widgets.Board board=draw(screen,h);View master=find(board,"mod:enable:"+mod.id),details=find(board,"mod:"+mod.id);require(master!=null&&details!=null&&master!=details,"master and details share activation");
    AccessibilityNodeInfo info=new AccessibilityNodeInfo();master.accessibility.onInitializeAccessibilityNodeInfo(master,info);require(info.checkable&&info.checked&&info.role.equals("android.widget.Switch"),"master state not accessible");
    Widgets.Row row=(Widgets.Row)master;require(row.minimum>=144&&!row.label.singleLine&&!row.hint.singleLine,"large text/touch targets clipped");
    screen.defaults();require(ModManager.deletes==0&&ModManager.saved==null,"Y changed list state");screen.add();h.choose("mods:folder");require(h.picks==1,"Add did not route picker");click(screen,h,"mods:vanilla");require(h.plays==1&&h.vanilla,"vanilla action changed to regular start");
   }else if(args[0].equals("conflicts")){
    ModManager.diagnostics=ModFiles.map("errors",List.of(ModFiles.map("modId",mod.id,"file","patch.ips","owner","native FPS","offset",256L,"length",4L,"message","reserved")),"warnings",List.of(),"romfsWinners",List.of());h.page=ModScreens.Page.CONFLICTS;
    click(screen,h,"conflict:"+mod.id+":patch.ips");require(h.page==ModScreens.Page.DETAIL,"conflict did not jump to owner");
   }else{
    click(screen,h,"mod:"+mod.id);click(screen,h,"mod:options:"+mod.id);draw(screen,h);
    if(args[0].equals("required")){
      click(screen,h,"option:"+mod.id+":"+gid+":"+a);click(screen,h,"mods:options:save");require(ModManager.saved==null&&h.message.contains("options_required"),"required cardinality saved");
    }else if(args[0].equals("gate")){
      h.allowed=false;click(screen,h,"option:"+mod.id+":"+gid+":"+b);require(h.retry!=null,"locked choice lost retry");h.allowed=true;h.retry.run();click(screen,h,"mods:options:save");require(ModFiles.list(ModFiles.object(ModManager.saved.data.get("chosenOptions")).get(gid)).equals(List.of(b)),"Close retry did not apply intended choice");
    }else{
      click(screen,h,"option:"+mod.id+":"+gid+":"+b);
      if(args[0].equals("cancel")){click(screen,h,"mods:options:cancel");require(ModManager.saved==null&&mod.roots().get(0).equals(ModFiles.object(options.get(0)).get("root")),"cancel leaked draft");}
      else if(args[0].equals("defaults")){screen.defaults();click(screen,h,"mods:options:save");require(ModManager.saved.roots().get(0).equals(ModFiles.object(options.get(0)).get("root")),"defaults not restored");}
      else if(args[0].equals("back")){require(screen.back()&&h.choices!=null,"dirty B discarded silently");h.choose("mods:draft:keep");require(h.page==ModScreens.Page.OPTIONS&&ModManager.saved==null,"keep editing saved");}
      else {screen.plus();require(h.plays==0&&h.choices!=null,"Start bypassed dirty draft");if(args[0].equals("discard-play")){h.choose("mods:draft:discard");require(h.plays==1&&ModManager.saved==null,"discard/start saved draft");}else{h.choose("mods:draft:save");require(ModManager.saved!=null&&h.plays==0,"Save/start did not await worker");draw(screen,h);ModManager.busy=false;ModManager.ok=true;ModManager.generation++;screen.poll();require(h.plays==1,"saved draft did not start");}}
    }
   }
   System.out.println("passed "+args[0]);
  }finally{ModLaunch.QUEUE.shutdownNow();}
 }
}'''


class ModScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('javac'):
            raise unittest.SkipTest('host JDK required')
        cls.temp = tempfile.TemporaryDirectory(prefix='mod-screens-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        symbols = sorted(set(re.findall(r'Strings\.([A-Z][A-Z_]+)', (JAVA / 'ModScreens.java').read_text())))
        strings = 'package com.aure.totk.setup; class Strings {' + ''.join(f'static final String {s}="{s}";' for s in symbols) + 'static String bytes(long n){return "bytes="+n;}}'
        files = []
        for name, source in {**STUBS, 'Strings.java': strings, 'ModStoreProbe.java': STORE_PROBE, 'ModScreensProbe.java': PROBE}.items():
            p = cls.work / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(source); files.append(p)
        cls.classes = cls.work / 'classes'
        subprocess.run(['javac', '--release', '17', '-d', str(cls.classes), *map(str, files),
                        *map(str, (JAVA / p for p in ('ModScreens.java', 'ModImport.java', 'ModFiles.java', 'ModStore.java', 'ModPackage.java', 'ModBaseImage.java', 'ModLaunch.java', 'SaveManager.java', 'Settings.java', 'GameLock.java')))],
                       check=True, text=True, timeout=30)

    def test_controller_drafts_actions_and_accessibility(self):
        for mode in ('order', 'order-cancel', 'list-controls', 'conflicts', 'required', 'gate', 'cancel', 'defaults', 'back', 'discard-play', 'save-play'):
            with self.subTest(mode=mode):
                p = subprocess.run(['java', '-cp', str(self.classes), 'com.aure.totk.setup.ModScreensProbe', mode,
                                    tempfile.mkdtemp(dir=self.work)], capture_output=True, text=True, timeout=15)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == '__main__':
    unittest.main()
