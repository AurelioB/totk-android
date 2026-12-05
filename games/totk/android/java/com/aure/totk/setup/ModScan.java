package com.aure.totk.setup;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;

/** Bounded directory-only discovery; payload reads and adoption require an explicit review action. */
final class ModScan {
    static final class Folder {
        final File directory;
        final String identity;
        String problem;
        Folder(File directory, String problem) throws IOException { this.directory = directory; this.problem = problem; identity = key(directory); }
    }
    static String key(File directory) throws IOException {
        BasicFileAttributes a = Files.readAttributes(directory.toPath(), BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
        if (!a.isDirectory() || a.isSymbolicLink() || a.fileKey() == null) throw new IOException("Folder must be a real, identifiable directory");
        return a.fileKey().toString();
    }
    static boolean managed(File directory) {
        String name = directory.getName();
        return name.startsWith(".") || name.matches("[a-f0-9-]{36}") || new File(directory, "mod.json").exists();
    }
    static List<Folder> scan(ModStore store, File inbox, ModFiles.Cancel cancel) throws IOException {
        List<Folder> found = new ArrayList<>(); int[] remaining = {4096};
        for (File parent : inbox == null ? List.of(store.root) : List.of(store.root, inbox)) {
            if (!parent.exists()) continue;
            key(parent);
            Set<String> legacyPaths = new HashSet<>();
            File manifest = new File(store.root, "manifest.tsv");
            if (parent.equals(store.root) && manifest.exists()) {
                try (BufferedReader in = new BufferedReader(new FileReader(manifest, StandardCharsets.UTF_8))) {
                    for (String line; (line = ModPackage.line(in)) != null;) {
                        if (line.isEmpty() || line.startsWith("#")) continue;
                        String path = line.split("\t", -1)[0]; ModFiles.path(path); legacyPaths.add(path.split("/", 2)[0]);
                    }
                }
            }
            try (DirectoryStream<Path> children = Files.newDirectoryStream(parent.toPath())) {
                for (Path child : children) {
                    cancel.check(); File dir = child.toFile();
                    if (managed(dir) || parent.equals(store.root) && (dir.getName().equals("romfs") || dir.getName().equals("exefs") || legacyPaths.contains(dir.getName()))) continue;
                    if (!Files.isDirectory(child, LinkOption.NOFOLLOW_LINKS)) continue;
                    if (found.size() == 256) throw new IOException("At most 256 new folders per scan; review these folders first");
                    String problem;
                    try { problem = content(dir, cancel, remaining, 0) ? "" : "No romfs, romfslite, exefs or romfs_ext content found"; }
                    catch (IOException invalid) { problem = invalid.getMessage(); }
                    found.add(new Folder(dir, problem));
                }
            }
        }
        found.sort(Comparator.comparing(f -> f.directory.getPath(), ModFiles.UTF8)); return found;
    }
    private static boolean content(File dir, ModFiles.Cancel cancel, int[] remaining, int depth) throws IOException {
        if (!ModImport.layout(dir.getName()).isEmpty()) {
            try (DirectoryStream<Path> payload = Files.newDirectoryStream(dir.toPath())) { return payload.iterator().hasNext(); }
        }
        cancel.check(); key(dir);
        if (--remaining[0] < 0 || depth > ModImport.MAX_DEPTH + 8) throw new IOException("Folder discovery limit reached; import this folder directly");
        try (DirectoryStream<Path> children = Files.newDirectoryStream(dir.toPath())) {
            for (Path path : children) {
                if (--remaining[0] < 0) throw new IOException("Folder discovery limit reached; import this folder directly");
                cancel.check(); String name = path.getFileName().toString(); if (ModImport.junk(name)) continue;
                if (!Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) continue;
                if (!ModImport.layout(name).isEmpty() || name.equals("exefs_patches")) {
                    try (DirectoryStream<Path> payload = Files.newDirectoryStream(path)) { if (payload.iterator().hasNext()) return true; }
                } else if (content(path.toFile(), cancel, remaining, depth + 1)) return true;
            }
        }
        return false;
    }
    interface Rename { void move(File from, File to) throws IOException; }
    static ModPackage adopt(ModStore store, Folder folder, File inbox, boolean confirmed, ModFiles.Cancel cancel, ModFiles.Progress progress) throws IOException {
        return adopt(store, folder, inbox, confirmed, cancel, progress, ModFiles::move);
    }
    static ModPackage adopt(ModStore store, Folder folder, File inbox, boolean confirmed, ModFiles.Cancel cancel, ModFiles.Progress progress, Rename rename) throws IOException {
        if (!confirmed) throw new ModFiles.Invalid("review_required", "Confirm the folder before adoption");
        if (!folder.problem.isEmpty()) throw new IOException(folder.problem);
        File source = folder.directory.getCanonicalFile();
        store = new ModStore(store.game.getCanonicalFile(), store.nativeApi);
        allowed(store, inbox, source);
        if (!folder.identity.equals(key(source))) throw new IOException("The source folder changed; scan again");
        ModImport.Session session = new ModImport.Session(store.root, source.getName(), cancel, progress);
        session.defaultPatches = false;
        session.adoptedSource = source;
        Transfer transfer = new Transfer(store, session.staging, source, folder.identity);
        session.beforeClose = () -> transfer.finish(false);
        session.mover = (from, to, node) -> transfer.move(from, to, node, rename);
        try {
            ModImport.addTree(session, source, false, true);
            ModPackage pack = ModPackage.discover(session, store);
            session.beforeCommit = () -> {
                List<Object> ids = new ArrayList<>();
                for (ModPackage.Candidate c : pack.candidates) { ids.add(c.mod.id); ModFiles.object(c.mod.data.get("source")).put("adoption", transfer.token); }
                transfer.state.put("ids", ids); transfer.save();
            };
            session.afterCommit = () -> transfer.finish(true);
            return pack;
        } catch (IOException | RuntimeException failed) { session.close(); throw failed; }
    }
    private static void allowed(ModStore store, File inbox, File source) throws IOException {
        File parent = source.getParentFile();
        if (Files.isSymbolicLink(source.toPath()) || managed(source) || !(parent.equals(store.root.getCanonicalFile()) || inbox != null && parent.equals(inbox.getCanonicalFile()))) throw new IOException("Source is no longer in a scanned folder");
        if (!source.getCanonicalFile().equals(new File(parent.getCanonicalFile(), source.getName()))) throw new IOException("Source path contains a link");
    }
    static void recover(ModStore store, File inbox) throws IOException {
        if (!store.root.exists()) return;
        try (DirectoryStream<Path> children = Files.newDirectoryStream(store.root.toPath(), ".installing-*")) {
            for (Path child : children) {
                File file = new File(child.toFile(), ".adoption.json"); if (!file.exists()) continue;
                Map<String, Object> state = ModFiles.read(file); File source = new File(ModFiles.string(state, "source")); allowed(store, inbox, source);
                Transfer transfer = new Transfer(store, child.toFile(), state); transfer.finish(false); ModFiles.delete(child.toFile());
            }
        }
    }
    private static final class Transfer {
        final ModStore store; final File stage, source, journal, moves;
        final Map<String, Object> state; final String token;
        boolean finished;
        Transfer(ModStore store, File stage, File source, String identity) throws IOException {
            this(store, stage, ModFiles.map("source", source.getPath(), "identity", identity, "token", ModFiles.newId(), "ids", new ArrayList<>())); save();
        }
        Transfer(ModStore store, File stage, Map<String, Object> state) throws IOException {
            this.store = store; this.stage = stage; this.state = state; source = new File(ModFiles.string(state, "source")); token = ModFiles.string(state, "token"); ModFiles.id(token);
            journal = new File(stage, ".adoption.json"); moves = new File(stage, ".adoption-moves.tsv");
        }
        void save() throws IOException { ModFiles.atomic(journal, ModFiles.json(state)); }
        String path(File file) throws IOException {
            Path p = file.getAbsoluteFile().toPath();
            if (p.startsWith(source.toPath())) return "source/" + ModFiles.path(source.toPath().relativize(p).toString());
            return "store/" + ModFiles.path(store.root.getAbsoluteFile().toPath().relativize(p).toString());
        }
        File resolve(String path) throws IOException {
            if (path.startsWith("source/")) return ModFiles.child(source, path.substring(7));
            if (!path.startsWith("store/")) throw new IOException("Invalid adoption move");
            String relative = ModFiles.path(path.substring(6)), top = relative.split("/", 2)[0];
            if (!top.equals(stage.getName()) && !top.matches("\\.installing-[a-f0-9-]{36}")) throw new IOException("Invalid adoption staging path");
            return ModFiles.child(store.root, relative);
        }
        boolean move(File from, File to, ModLocal.Node node, Rename rename) throws IOException {
            if (!ModFiles.string(state, "identity").equals(key(source))) throw new IOException("The source folder changed");
            String line = path(from) + "\t" + path(to) + "\n";
            try (FileOutputStream out = new FileOutputStream(moves, true)) { out.write(line.getBytes(StandardCharsets.UTF_8)); out.getFD().sync(); }
            ModFiles.syncDir(stage);
            File anchored = node == null ? from : new File(node.sourcePath);
            try { rename.move(anchored, to); return true; }
            catch (AtomicMoveNotSupportedException crossDevice) {
                if (node == null) throw crossDevice;
                if (stage.getUsableSpace() < node.stat.st_size + ModImport.MIN_FREE) throw new ModFiles.Invalid("no_space", "Keep 256 MiB free on the selected game storage");
                Files.copy(Path.of(node.path()), to.toPath()); return false;
            }
        }
        void finish(boolean committed) throws IOException {
            if (finished) return;
            List<Object> ids = ModFiles.list(state.get("ids"));
            if (!committed && !ids.isEmpty()) {
                committed = true;
                for (Object id : ids) {
                    ModFiles.id((String) id); File file = ModFiles.child(store.root, id + "/mod.json");
                    if (!file.exists() || !token.equals(ModFiles.object(ModFiles.read(file).get("source")).get("adoption"))) { committed = false; break; }
                }
            }
            if (committed) {
                if (source.exists()) { if (!ModFiles.string(state, "identity").equals(key(source))) throw new IOException("Installed, but the source folder changed; remove its leftovers manually"); ModFiles.delete(source); ModFiles.syncDir(source.getParentFile()); }
            } else {
                if (!ModFiles.string(state, "identity").equals(key(source))) throw new IOException("The source folder changed; keep the adoption staging for recovery");
                rollback();
            }
            Files.deleteIfExists(journal.toPath()); Files.deleteIfExists(moves.toPath()); ModFiles.syncDir(stage); finished = true;
        }
        private void rollback() throws IOException {
            if (!moves.exists()) return;
            try (RandomAccessFile in = new RandomAccessFile(moves, "r")) {
                byte[] block = new byte[8192], line = new byte[8 * ModImport.MAX_PATH + 2]; int size = 0;
                long end = in.length(); boolean complete = end == 0; if (end > 0) { in.seek(end - 1); complete = in.read() == '\n'; }
                while (end > 0) {
                    long start = Math.max(0, end - block.length); int length = (int) (end - start); in.seek(start); in.readFully(block, 0, length);
                    for (int i = length - 1; i >= 0; i--) {
                        byte b = block[i]; if (!complete) { if (b == '\n') complete = true; continue; }
                        if (b == '\n') { restore(line, size); size = 0; }
                        else { if (size == line.length) throw new IOException("Adoption move path exceeds limits"); line[size++] = b; }
                    }
                    end = start;
                }
                if (complete) restore(line, size);
            }
        }
        private void restore(byte[] bytes, int size) throws IOException {
            if (size == 0) return;
            for (int i = 0, j = size - 1; i < j; i++, j--) { byte b = bytes[i]; bytes[i] = bytes[j]; bytes[j] = b; }
            String[] fields = new String(bytes, 0, size, StandardCharsets.UTF_8).split("\t", -1); if (fields.length != 2) throw new IOException("Invalid adoption log");
            File from = resolve(fields[0]), to = resolve(fields[1]);
            if (!from.exists() && to.exists()) { ModFiles.mkdir(from.getParentFile()); ModFiles.move(to, from); }
        }
    }
    private ModScan() { }
}
