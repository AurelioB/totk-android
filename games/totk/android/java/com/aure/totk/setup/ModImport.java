package com.aure.totk.setup;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.*;

/** Streaming import primitives adapted from PR #58; a session stages source content, never replaces the catalog. */
final class ModImport {
    static final int MAX_FILES = 200_000, MAX_ENTRIES = 800_000, MAX_DEPTH = 32, MAX_PATH = 4095;
    static final long MAX_BYTES = 64L << 30, MIN_FREE = 256L << 20;
    static boolean junk(String name) { return name.startsWith(".") || name.equals("__MACOSX") || name.equalsIgnoreCase("desktop.ini") || name.equalsIgnoreCase("Thumbs.db"); }
    static boolean required(String path) {
        String p = path.toLowerCase(Locale.ROOT);
        return p.endsWith(".tkcl") || p.contains("/cheats/") || p.startsWith("cheats/") || p.endsWith(".tkch") || p.endsWith(".nso") || p.endsWith(".npdm")
                || p.endsWith(".dll") || p.endsWith(".exe") || p.endsWith(".sh") || p.endsWith(".bat") || p.endsWith(".so") || p.endsWith(".nro");
    }
    static final class Entry {
        final String path, sha; final long bytes;
        Entry(String path, String sha, long bytes) { this.path = path; this.sha = sha; this.bytes = bytes; }
    }
    static final class Session implements Closeable {
        final File staging, raw;
        final String source;
        final ModFiles.Cancel cancel;
        final ModFiles.Progress progress;
        final List<Entry> files = new ArrayList<>();
        final List<String> unsupported = new ArrayList<>();
        private final Set<String> entries = new HashSet<>();
        private final Set<String> directories = new HashSet<>(), outputs = new HashSet<>();
        private final byte[] buffer = new byte[64 << 10];
        long bytes; int ignored, count;
        boolean retained;
        Session(File version, String source, ModFiles.Cancel cancel, ModFiles.Progress progress) throws IOException {
            this.source = source; this.cancel = cancel; this.progress = progress;
            ModFiles.mkdir(version); staging = new File(version, ".installing-" + ModFiles.newId()); raw = new File(staging, "raw"); ModFiles.mkdir(raw);
        }
        private String entry(String path, boolean directory) throws IOException {
            cancel.check();
            path = ModFiles.path(path);
            if (++count > MAX_ENTRIES) throw new ModFiles.Invalid("too_many", "More than " + MAX_ENTRIES + " entries");
            if (!entries.add(path)) throw new ModFiles.Invalid("duplicate", path);
            String[] parts = path.split("/");
            int content = contentAt(parts);
            if (content >= 0 && parts.length - content - 2 > MAX_DEPTH) throw new ModFiles.Invalid("bad_path", "Content depth exceeds 32: " + path);
            for (int i = 1; i < parts.length; i++) {
                String parent = String.join("/", Arrays.copyOf(parts, i));
                if (outputs.contains(parent)) throw new ModFiles.Invalid("collision", parent);
                directories.add(parent);
            }
            if (directory) { if (outputs.contains(path)) throw new ModFiles.Invalid("collision", path); directories.add(path); }
            else { if (directories.contains(path)) throw new ModFiles.Invalid("collision", path); outputs.add(path); }
            return path;
        }
        void directory(String path) throws IOException { entry(path, true); }
        private boolean wanted(String path) {
            String[] parts = path.split("/");
            String lower = path.toLowerCase(Locale.ROOT);
            if (lower.endsWith(".exe") || lower.endsWith(".dll") || lower.endsWith(".sh") || lower.endsWith(".bat") || lower.endsWith(".so")) return false;
            for (String part : parts) if (junk(part)) return false;
            if (contentPrefix(path) != null) return true;
            String name = parts[parts.length - 1];
            return name.equals("info.json") || name.endsWith(".tkproj") || name.equals("manifest.tsv");
        }
        /** Owns neither source nor the source URI. All inflated bytes, including ignored entries, share the budget. */
        /** Existing local legacy bytes need no second GB-scale copy on link-capable filesystems. */
        void addLegacy(String path, File source) throws IOException {
            ModFiles.path(path);
            BasicFileAttributes attrs = Files.readAttributes(source.toPath(), BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
            if (!attrs.isRegularFile() || attrs.isSymbolicLink()) throw new ModFiles.Invalid("link_or_special", path);
            if (!wanted(path)) { try (InputStream in = new FileInputStream(source)) { add(path, in); } return; }
            File target = ModFiles.child(raw, canonical(path)); ModFiles.mkdir(target.getParentFile());
            try { Files.createLink(target.toPath(), source.toPath()); }
            catch (UnsupportedOperationException | FileSystemException unavailable) { try (InputStream in = new FileInputStream(source)) { add(path, in); } return; }
            entry(path, false);
            if (files.size() == MAX_FILES || attrs.size() > MAX_BYTES - bytes) throw new ModFiles.Invalid("too_big", "Legacy import exceeds content limits");
            if (metadata(path) && attrs.size() > ModFiles.JSON_LIMIT || patch(path) && attrs.size() > 1 << 20) throw new ModFiles.Invalid("metadata", path + " exceeds 1 MiB");
            MessageDigest sha = ModFiles.digest();
            try (InputStream in = Files.newInputStream(source.toPath(), LinkOption.NOFOLLOW_LINKS)) {
                for (int n; (n = in.read(buffer)) != -1;) { cancel.check(); bytes += n; if (bytes > MAX_BYTES) throw new ModFiles.Invalid("too_big", path); sha.update(buffer, 0, n); progress.update("Checking legacy files", bytes, files.size(), path); }
            }
            files.add(new Entry(canonical(path), ModFiles.hex(sha.digest()), attrs.size()));
        }
        void add(String path, InputStream in) throws IOException { add(path, in, null); }
        private void add(String path, InputStream in, ZipEntry zip) throws IOException {
            path = entry(path, false);
            boolean take = wanted(path);
            if (take && files.size() == MAX_FILES) throw new ModFiles.Invalid("too_many", "More than " + MAX_FILES + " files");
            if (!take) { ignored++; if (unsupported.size() < 500 && required(path) && !Arrays.stream(path.split("/")).anyMatch(ModImport::junk)) unsupported.add(path); }
            File target = take ? ModFiles.child(raw, canonical(path)) : null;
            if (take) { ModFiles.mkdir(target.getParentFile()); space(); }
            MessageDigest sha = ModFiles.digest(); CRC32 crc = new CRC32(); long size = 0;
            try (OutputStream out = take ? Files.newOutputStream(target.toPath(), StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE) : OutputStream.nullOutputStream()) {
                for (int n; (n = in.read(buffer)) != -1;) {
                    cancel.check(); if (n == 0) continue;
                    if (n > MAX_BYTES - bytes) throw new ModFiles.Invalid("too_big", "Decoded content exceeds 64 GiB");
                    bytes += n; size += n;
                    if ((bytes >>> 26) != ((bytes - n) >>> 26)) space();
                    if (take && metadata(path) && size > ModFiles.JSON_LIMIT) throw new ModFiles.Invalid("metadata", path + " exceeds 1 MiB");
                    if (take && patch(path) && size > 1 << 20) throw new ModFiles.Invalid("patch_limit", path + " exceeds 1 MiB");
                    out.write(buffer, 0, n); sha.update(buffer, 0, n); crc.update(buffer, 0, n);
                    progress.update("Copying", bytes, files.size(), path);
                }
            } catch (FileAlreadyExistsException duplicate) { throw new ModFiles.Invalid("duplicate", path); }
            if (zip != null && (size != zip.getSize() || crc.getValue() != zip.getCrc())) throw new ModFiles.Invalid("bad_zip", "CRC or size mismatch: " + path);
            if (take) { try (java.nio.channels.FileChannel ch = java.nio.channels.FileChannel.open(target.toPath(), StandardOpenOption.WRITE)) { ch.force(true); }
                files.add(new Entry(canonical(path), ModFiles.hex(sha.digest()), size)); }
        }
        private void space() throws IOException { if (staging.getUsableSpace() < MIN_FREE) throw new ModFiles.Invalid("no_space", "Keep 256 MiB free on the selected game storage"); }
        @Override public void close() throws IOException { if (!retained) ModFiles.delete(staging); }
    }
    static boolean metadata(String path) { return path.endsWith(".json") || path.endsWith(".tkproj"); }
    static boolean patch(String path) { String p = path.toLowerCase(Locale.ROOT); return p.endsWith(".ips") || p.endsWith(".ips32") || p.endsWith(".pchtxt"); }
    static int contentAt(String[] parts) {
        for (int i = 0; i < parts.length; i++) {
            if (parts[i].equals("options") && i + 3 < parts.length) { i += 2; continue; }
            if (parts[i].equalsIgnoreCase("romfs") || parts[i].equalsIgnoreCase("exefs")) return i;
        }
        return -1;
    }
    static String contentPrefix(String path) {
        String[] parts = path.split("/"); int at = contentAt(parts);
        if (at >= 0 && at < parts.length - 1) return String.join("/", Arrays.copyOf(parts, at));
        for (int i = 0; i < parts.length - 2; i++) if (parts[i].equals("exefs_patches")) return String.join("/", Arrays.copyOf(parts, i + 2));
        return null;
    }
    static String canonical(String path) {
        String[] parts = path.split("/"); int at = contentAt(parts); if (at >= 0) parts[at] = parts[at].toLowerCase(Locale.ROOT);
        return String.join("/", parts);
    }
    static void addTree(Session session, File root, boolean selectedRomfs) throws IOException {
        addTree(session, root, selectedRomfs, false);
    }
    static void addTree(Session session, File root, boolean selectedRomfs, boolean legacyLinks) throws IOException {
        if (Files.isSymbolicLink(root.toPath())) throw new ModFiles.Invalid("link", root.toString());
        Files.walkFileTree(root.toPath(), new SimpleFileVisitor<Path>() {
            private String relative(Path path) { String p = root.toPath().relativize(path).toString().replace(File.separatorChar, '/'); return selectedRomfs ? "romfs/" + p : root.getName().equalsIgnoreCase("exefs") ? "exefs/" + p : p; }
            @Override public FileVisitResult preVisitDirectory(Path dir, BasicFileAttributes attrs) throws IOException {
                session.cancel.check(); if (!dir.equals(root.toPath())) session.directory(relative(dir)); return FileVisitResult.CONTINUE;
            }
            @Override public FileVisitResult visitFile(Path file, BasicFileAttributes attrs) throws IOException {
                if (!attrs.isRegularFile() || attrs.isSymbolicLink()) throw new ModFiles.Invalid("link_or_special", relative(file));
                if (legacyLinks) { session.addLegacy(relative(file), file.toFile()); return FileVisitResult.CONTINUE; }
                try (InputStream in = Files.newInputStream(file, LinkOption.NOFOLLOW_LINKS)) { session.cancel.attach(in); session.add(relative(file), in); }
                finally { session.cancel.attach(null); }
                return FileVisitResult.CONTINUE;
            }
            @Override public FileVisitResult visitFileFailed(Path file, IOException error) throws IOException { throw error; }
        });
    }
    /** ZipFile needs seekable bytes to authenticate Unix types in the central directory before any extraction. */
    static void addZip(Session session, InputStream source) throws IOException {
        File archive = new File(session.staging, "source.zip");
        try {
            try (BufferedInputStream in = new BufferedInputStream(source); FileOutputStream out = new FileOutputStream(archive)) {
                in.mark(4); byte[] magic = in.readNBytes(4); in.reset();
                if (Arrays.equals(magic, new byte[]{'T', 'K', 'P', 'K'})) throw new ModFiles.Invalid("tkcl", "Native changelogs are not full files. Export full-file output or obtain a source folder/ZIP.");
                if (magic.length != 4 || magic[0] != 'P' || magic[1] != 'K' || magic[2] != 3 && magic[2] != 5 || magic[3] != 4 && magic[3] != 6) throw new ModFiles.Invalid("bad_zip", "Not a ZIP archive");
                session.cancel.attach(in); long size = 0;
                for (int n; (n = in.read(session.buffer)) != -1;) { session.cancel.check(); size += n; if (size > MAX_BYTES) throw new ModFiles.Invalid("too_big", "Archive exceeds 64 GiB"); session.space(); out.write(session.buffer, 0, n); session.progress.update("Reading archive", size, 0, session.source); }
            } finally { session.cancel.attach(null); }
            checkDirectory(archive, session.cancel);
            try (ZipFile zip = new ZipFile(archive)) {
                for (Enumeration<? extends ZipEntry> all = zip.entries(); all.hasMoreElements();) {
                    ZipEntry e = all.nextElement(); String path = e.getName();
                    if (e.isDirectory()) { session.directory(path.substring(0, path.length() - 1)); continue; }
                    try (InputStream in = zip.getInputStream(e)) { session.cancel.attach(in); session.add(path, in, e); }
                    finally { session.cancel.attach(null); }
                }
            }
        } catch (ZipException | EOFException bad) { throw new ModFiles.Invalid("bad_zip", bad.getMessage()); }
        finally { Files.deleteIfExists(archive.toPath()); }
    }
    private static int u16(RandomAccessFile f) throws IOException { return f.readUnsignedByte() | f.readUnsignedByte() << 8; }
    private static long u32(RandomAccessFile f) throws IOException { return u16(f) | (long) u16(f) << 16; }
    private static long u64(RandomAccessFile f) throws IOException { long lo = u32(f), hi = u32(f); if (hi > 0x7fffffffL) throw new ModFiles.Invalid("bad_zip", "ZIP64 overflow"); return lo | hi << 32; }
    private static void checkDirectory(File archive, ModFiles.Cancel cancel) throws IOException {
        try (RandomAccessFile f = new RandomAccessFile(archive, "r")) {
            long end = -1;
            for (long p = f.length() - 22, min = Math.max(0, p - 65535); p >= min; p--) {
                f.seek(p); if (u32(f) == 0x06054b50L) { f.seek(p + 20); if (p + 22 + u16(f) == f.length()) { end = p; break; } }
            }
            if (end < 0) throw new ModFiles.Invalid("bad_zip", "Missing end directory");
            f.seek(end + 4); if (u16(f) != 0 || u16(f) != 0) throw new ModFiles.Invalid("bad_zip", "Split archives unsupported");
            long diskCount = u16(f), count = u16(f), size = u32(f), start = u32(f), directoryEnd = end;
            if (count == 65535 || size == 0xffffffffL || start == 0xffffffffL) {
                if (end < 20) throw new ModFiles.Invalid("bad_zip", "Missing ZIP64 locator");
                f.seek(end - 20); if (u32(f) != 0x07064b50L || u32(f) != 0) throw new ModFiles.Invalid("bad_zip", "ZIP64 locator");
                long z64 = u64(f); if (u32(f) != 1 || z64 > end - 56) throw new ModFiles.Invalid("bad_zip", "ZIP64 bounds");
                f.seek(z64); if (u32(f) != 0x06064b50L) throw new ModFiles.Invalid("bad_zip", "ZIP64 directory");
                long recordSize = u64(f); if (recordSize < 44 || z64 + 12 + recordSize != end - 20) throw new ModFiles.Invalid("bad_zip", "ZIP64 size");
                f.seek(z64 + 16); if (u32(f) != 0 || u32(f) != 0) throw new ModFiles.Invalid("bad_zip", "Split ZIP64");
                diskCount = u64(f); count = u64(f); size = u64(f); start = u64(f); directoryEnd = z64;
            }
            if (count == 0 || count > MAX_ENTRIES || diskCount != count || start < 0 || size > 256L << 20 || start > directoryEnd || size != directoryEnd - start)
                throw new ModFiles.Invalid("bad_zip", "Directory bounds or entry limit");
            f.seek(start);
            for (long i = 0; i < count; i++) {
                cancel.check(); long at = f.getFilePointer();
                if (at > directoryEnd - 46 || u32(f) != 0x02014b50L) throw new ModFiles.Invalid("bad_zip", "Central entry");
                int made = u16(f); f.seek(at + 8); int flags = u16(f); if ((flags & 1) != 0) throw new ModFiles.Invalid("bad_zip", "Encrypted archive");
                f.seek(at + 28); int name = u16(f), extra = u16(f), comment = u16(f), disk = u16(f); f.seek(at + 38); long attrs = u32(f);
                int type = (int) (attrs >>> 16) & 0170000;
                if (disk != 0 || (made >>> 8 == 3 && type != 0 && type != 0100000 && type != 0040000)) throw new ModFiles.Invalid("link_or_special", "Archive entry " + i);
                long next = at + 46 + name + extra + comment; if (next > directoryEnd || name == 0) throw new ModFiles.Invalid("bad_zip", "Entry length");
                f.seek(next);
            }
            if (f.getFilePointer() != directoryEnd) throw new ModFiles.Invalid("bad_zip", "Directory trailing data");
        }
    }
    private ModImport() { }
}
