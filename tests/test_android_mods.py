"""Host JVM exercises of the production mod importer (synthetic payloads only)."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / 'games/totk/android/java/com/aure/totk/setup'
PROBE = r'''package com.aure.totk.setup;
import java.io.*;
import java.nio.file.*;
public class ModImportProbe {
  public static void main(String[] args) throws Exception {
    File version = new File(args[1]); ModFiles.Cancel cancel = new ModFiles.Cancel();
    try (ModImport.Session s = new ModImport.Session(version, "source", cancel, (p,b,n,d)->{})) {
      if (args[0].equals("cancel")) { s.add("romfs/new", new ByteArrayInputStream(new byte[]{1})); cancel.cancel(); s.add("romfs/other", new ByteArrayInputStream(new byte[]{2})); }
      else if (args[0].equals("zip")) ModImport.addZip(s, new FileInputStream(args[2]));
      else ModImport.addTree(s, new File(args[2]), args[0].equals("romfs"));
      for (ModImport.Entry e : s.files) System.out.println(e.path + "\t" + e.bytes + "\t" + e.sha);
    } catch (IOException bad) { System.err.println(bad.getMessage()); System.exit(7); }
  }
}'''


class ModImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('javac') or not shutil.which('java'):
            raise unittest.SkipTest('host JDK required')
        cls.temp = tempfile.TemporaryDirectory(prefix='mod-import-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        probe = cls.work / 'ModImportProbe.java'
        probe.write_text(PROBE)
        cls.classes = cls.work / 'classes'
        subprocess.run(['javac', '--release', '17', '-d', str(cls.classes), str(probe),
                        *map(str, (JAVA / p for p in ('ModImport.java', 'ModFiles.java', 'SaveManager.java', 'Settings.java', 'GameLock.java')))],
                       check=True, text=True, timeout=30)

    def setUp(self):
        self.case = Path(tempfile.mkdtemp(dir=self.work))
        self.version = self.case / 'mods/v143'
        self.version.mkdir(parents=True)
        self.previous = self.version / 'previous/base/romfs/file'
        self.previous.parent.mkdir(parents=True)
        self.previous.write_bytes(b'unchanged')

    def run_import(self, source, mode='zip', error=None):
        p = subprocess.run(['java', '-cp', str(self.classes), 'com.aure.totk.setup.ModImportProbe', mode,
                            str(self.version), str(source)], text=True, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 7 if error else 0, p.stderr)
        if error:
            self.assertIn(error, p.stderr)
        self.assertEqual(self.previous.read_bytes(), b'unchanged')
        self.assertEqual(sorted(p.name for p in self.version.iterdir()), ['previous'])
        return p.stdout

    def archive(self, entries):
        path = self.case / 'source.zip'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, data in entries:
                z.writestr(name, data)
        return path

    def test_folder_zip_parity_and_explicit_romfs_tree(self):
        entries = [('Wrapper/romfs/Pack/a', b'abc'), ('Wrapper/exefs/mod.pchtxt', b'patch')]
        tree = self.case / 'tree'
        for name, data in entries:
            file = tree / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        zipped = self.run_import(self.archive(entries))
        folder = self.run_import(tree, 'tree')
        self.assertEqual(sorted(zipped.splitlines()), sorted(folder.splitlines()))
        self.assertIn('romfs/Pack/a\t3\t', self.run_import(tree / 'Wrapper/romfs', 'romfs'))

    def test_validates_wrappers_and_ignored_entries_before_layout(self):
        for path in ('../mod/romfs/a', '/mod/romfs/a', 'C:/mod/romfs/a', 'bad/../romfs/a',
                     'junk/../../readme', 'mod\\romfs/a', 'bad\tname/romfs/a', 'a/./romfs/f'):
            with self.subTest(path=path):
                self.run_import(self.archive([(path, b'x')]), error='bad_path')

    def test_duplicates_case_aliases_and_file_directory_collisions(self):
        for entries in ([('romfs/a', b'a'), ('romfs/a', b'b')],
                        [('ROMFS/a', b'a'), ('romfs/a', b'b')],
                        [('romfs/a', b'a'), ('romfs/a/b', b'b')]):
            self.run_import(self.archive(entries), error='duplicate' if entries[0][0].lower() == entries[1][0].lower() else 'collision')

    def test_rejects_unix_zip_symlink_and_local_special_file(self):
        z = self.case / 'link.zip'
        with zipfile.ZipFile(z, 'w') as out:
            info = zipfile.ZipInfo('romfs/link'); info.create_system = 3; info.external_attr = (0o120777 << 16)
            out.writestr(info, 'target')
        self.run_import(z, error='link_or_special')
        tree = self.case / 'tree'; (tree / 'romfs').mkdir(parents=True)
        (tree / 'romfs/link').symlink_to(self.previous)
        self.run_import(tree, 'tree', 'link_or_special')
        (tree / 'romfs/link').unlink(); os.mkfifo(tree / 'romfs/fifo')
        self.run_import(tree, 'tree', 'link_or_special')

    def test_truncated_zip_and_crc_failure_never_install(self):
        z = self.archive([('romfs/a', b'hello')]); data = z.read_bytes(); z.write_bytes(data[:-8])
        self.run_import(z, error='bad_zip')
        z = self.archive([('romfs/a', b'hello')]); data = bytearray(z.read_bytes())
        central = data.index(b'PK\x01\x02'); data[central + 16] ^= 1; z.write_bytes(data)
        self.run_import(z, error='bad_zip')

    def test_depth_metadata_patch_limits_and_cancel(self):
        self.run_import(self.archive([('/'.join(['wrapper'] * 43) + '/romfs/a', b'a')]), error='bad_path')
        self.run_import(self.archive([('options/g/info.json', b'x' * ((1 << 20) + 1))]), error='metadata')
        self.run_import(self.archive([('exefs/a.ips', b'x' * ((1 << 20) + 1))]), error='patch_limit')
        self.run_import(self.case, 'cancel', 'cancelled')


if __name__ == '__main__':
    unittest.main()
