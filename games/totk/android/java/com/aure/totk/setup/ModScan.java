package com.aure.totk.setup;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;

/** Bounded directory-only discovery; adoption copies through the ordinary import pipeline. */
final class ModScan {
    static final int MAX_FOLDERS = 256;
    static final String MARKER = ".totk-adopted";
    static final class Folder {
        final File directory;
        final String identity;
        String problem;
        Folder(File directory, String problem) throws IOException { this.directory = directory; this.problem = problem; identity = key(directory); }
    }
    static final class Result {
        final List<Folder> folders;
        final boolean more;
        final String warning;
        Result(List<Folder> folders, boolean more, boolean retained) {
            this.folders = folders;
            this.more = more;
            warning = (more ? "More folders not shown. Review these folders, then scan again." : "")
                    + (retained ? (more ? "\n" : "") + "Original folders of installed mods remain. Check the installed copies before deleting the originals." : "");
        }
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
    static Result scan(ModStore store, File inbox, ModFiles.Cancel cancel) throws IOException {
        Comparator<File> order = Comparator.comparing(File::getPath, ModFiles.UTF8);
        TreeSet<File> first = new TreeSet<>(order);
        Map<String, String> adopted = new HashMap<>();
        for (ModStore.Mod mod : store.load()) {
            Map<String, Object> state = adoption(mod);
            if (state != null) adopted.put(ModFiles.string(state, "source"), ModFiles.string(state, "identity"));
        }
        boolean more = false, retained = false;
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
                    String previous = adopted.get(dir.getCanonicalPath());
                    if (Files.exists(new File(dir, MARKER).toPath(), LinkOption.NOFOLLOW_LINKS) || previous != null && previous.equals(key(dir))) { retained = true; continue; }
                    first.add(dir);
                    if (first.size() > MAX_FOLDERS) { first.pollLast(); more = true; }
                }
            }
        }
        List<Folder> found = new ArrayList<>(); int[] remaining = {4096};
        for (File dir : first) {
            cancel.check(); String problem;
            try { problem = content(dir, cancel, remaining, 0) ? "" : "No romfs, romfslite, exefs or romfs_ext content found"; }
            catch (IOException invalid) { cancel.check(); problem = invalid.getMessage(); }
            found.add(new Folder(dir, problem));
        }
        return new Result(found, more, retained);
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
    interface Cleanup { void delete(File source) throws IOException; }
    static ModPackage adopt(ModStore store, Folder folder, File inbox, boolean confirmed, ModFiles.Cancel cancel, ModFiles.Progress progress) throws IOException {
        return adopt(store, folder, inbox, confirmed, cancel, progress, ModFiles::delete);
    }
    static ModPackage adopt(ModStore store, Folder folder, File inbox, boolean confirmed, ModFiles.Cancel cancel, ModFiles.Progress progress, Cleanup cleanup) throws IOException {
        if (!confirmed) throw new ModFiles.Invalid("review_required", "Confirm the folder before adoption");
        if (!folder.problem.isEmpty()) throw new IOException(folder.problem);
        File source = folder.directory.getCanonicalFile();
        ModStore canonical = new ModStore(store.game.getCanonicalFile(), store.nativeApi);
        allowed(canonical, inbox, source);
        if (!folder.identity.equals(key(source))) throw new IOException("The source folder changed; scan again");
        ModImport.Session session = new ModImport.Session(canonical.root, source.getName(), cancel, progress);
        session.defaultPatches = false;
        session.adoptedSource = source;
        try {
            ModImport.addTree(session, source, false);
            ModPackage pack = ModPackage.discover(session, canonical);
            Map<String, Object> state = ModFiles.map("source", source.getPath(), "identity", folder.identity, "ids", new ArrayList<>());
            session.beforeCommit = () -> {
                List<Object> ids = new ArrayList<>();
                for (ModPackage.Candidate c : pack.candidates) ids.add(c.mod.id);
                state.put("ids", ids);
                for (ModPackage.Candidate c : pack.candidates) ModFiles.object(c.mod.data.get("source")).put("adoption", state);
            };
            session.afterCommit = () -> session.adoptionWarning = retire(canonical, inbox, state, cleanup);
            return pack;
        } catch (IOException | RuntimeException failed) { session.close(); throw failed; }
    }
    private static void allowed(ModStore store, File inbox, File source) throws IOException {
        File parent = source.getParentFile();
        if (Files.isSymbolicLink(source.toPath()) || managed(source) || !(parent.equals(store.root.getCanonicalFile()) || inbox != null && parent.equals(inbox.getCanonicalFile()))) throw new IOException("Source is no longer in a scanned folder");
        if (!source.getCanonicalFile().equals(new File(parent.getCanonicalFile(), source.getName()))) throw new IOException("Source path contains a link");
    }
    private static Map<String, Object> adoption(ModStore.Mod mod) throws IOException {
        if (!mod.error.isEmpty()) return null;
        Object state = ModFiles.object(mod.data.get("source")).get("adoption");
        return state == null ? null : ModFiles.object(state);
    }
    /** Catalog recovery always rolls forward first; source cleanup never owns installed or staged bytes. */
    static void recover(ModStore store, File inbox) throws IOException {
        Set<String> seen = new HashSet<>();
        for (ModStore.Mod mod : store.load()) {
            Map<String, Object> state = adoption(mod);
            if (state == null || !seen.add(ModFiles.string(state, "source"))) continue;
            File source = new File(ModFiles.string(state, "source"));
            if (source.exists() && !Files.exists(new File(source, MARKER).toPath(), LinkOption.NOFOLLOW_LINKS)) retire(store, inbox, state, ModFiles::delete);
        }
    }
    private static String retire(ModStore store, File inbox, Map<String, Object> state, Cleanup cleanup) {
        File source;
        try { source = new File(ModFiles.string(state, "source")); }
        catch (IOException invalid) { return "Installed; the original folder was kept: " + invalid.getMessage(); }
        try {
            if (!source.exists()) return "";
            allowed(store, inbox, source);
            if (!ModFiles.string(state, "identity").equals(key(source))) throw new IOException("The source folder changed");
            List<Object> ids = ModFiles.list(state.get("ids"));
            if (ids.isEmpty()) throw new IOException("Missing installed mod identifiers");
            for (Object value : ids) {
                String id = (String) value; ModFiles.id(id);
                ModStore.Mod installed = new ModStore.Mod(ModFiles.read(ModFiles.child(store.root, id + "/mod.json")));
                ModStore.validate(installed, false);
                if (!ModFiles.json(state).equals(ModFiles.json(adoption(installed)))) throw new IOException("The installed copy changed");
                verify(store, installed);
            }
            // Persist the IDs before deletion too, so an interrupted/partial cleanup is not offered again.
            File marker = new File(source, MARKER);
            String text = String.join("\n", ids.toArray(new String[0])) + "\n";
            ModFiles.atomic(marker, text);
            try { cleanup.delete(source); ModFiles.syncDir(source.getParentFile()); return ""; }
            catch (IOException failed) {
                if (source.exists()) ModFiles.atomic(marker, text);
                return "Installed. The original copy can be deleted: " + source;
            }
        } catch (IOException failed) {
            return "Installed; the original folder was kept: " + source + "\n" + failed.getMessage();
        }
    }
    private static void verify(ModStore store, ModStore.Mod mod) throws IOException {
        ModFiles.Cancel cancel = new ModFiles.Cancel();
        File directory = ModFiles.child(store.root, mod.id);
        for (Object value : ModFiles.list(mod.data.get("romfsRoots"))) {
            Map<String, Object> root = ModFiles.object(value);
            File payload = ModFiles.child(directory, ModFiles.string(root, "path")), manifest = ModFiles.child(payload, "manifest.tsv");
            if (!ModFiles.sha(manifest, cancel).equals(ModFiles.string(root, "sha256"))) throw new IOException("Installed manifest is incomplete");
            long files = 0, bytes = 0;
            try (BufferedReader in = new BufferedReader(new FileReader(manifest, StandardCharsets.UTF_8))) {
                for (String line; (line = ModPackage.line(in)) != null;) {
                    if (line.isEmpty() || line.startsWith("#")) continue;
                    String[] fields = line.split("\t", -1);
                    if (fields.length != 4) throw new IOException("Installed manifest is incomplete");
                    File file = ModFiles.child(payload, fields[0]);
                    if (!Long.toString(file.length()).equals(fields[1]) || !ModFiles.sha(file, cancel).equals(fields[2])) throw new IOException("Installed file is incomplete: " + fields[0]);
                    files++; bytes += file.length();
                }
            }
            if (files != ModFiles.number(root, "files") || bytes != ModFiles.number(root, "bytes")) throw new IOException("Installed inventory is incomplete");
        }
        for (Object value : mod.patches()) {
            Map<String, Object> patch = ModFiles.object(value); File file = ModFiles.child(directory, ModFiles.string(patch, "path"));
            if (file.length() != ModFiles.number(patch, "bytes") || !ModFiles.sha(file, cancel).equals(ModFiles.string(patch, "sha256"))) throw new IOException("Installed patch is incomplete");
        }
    }
    private ModScan() { }
}
