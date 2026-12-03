package com.aure.totk.setup;

import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;
import java.util.concurrent.*;

/** One process-wide queue for mod mutations, preparation, moves and launch publication. Never used on the frame path. */
final class ModLaunch {
    static final ExecutorService QUEUE = Executors.newSingleThreadExecutor(r -> new Thread(r, "totk-mods"));
    interface Gate { void check() throws IOException; }
    interface Work<T> { T run() throws IOException; }
    static final class Storage {
        final File path; final Object key;
        Storage(File game) throws IOException { path = game.getCanonicalFile(); key = Files.readAttributes(path.toPath(), BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS).fileKey(); if (Files.isSymbolicLink(game.toPath())) throw new IOException("Game folder is a link"); }
        void check(File selected) throws IOException {
            if (!path.equals(selected.getCanonicalFile()) || !Objects.equals(key, Files.readAttributes(path.toPath(), BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS).fileKey())) throw new IOException("The selected game storage changed; open Mods again");
        }
    }
    static <T> T locked(File files, Gate gate, Work<T> work) throws IOException {
        gate.check();
        try (GameLock.Hold held = GameLock.hold(files)) { held.requireFree(); gate.check(); return work.run(); }
    }
    static void start(File files, ModStore store, boolean vanilla, ModFiles.Cancel cancel, ModFiles.Progress progress, Gate gate, long time, int pid, Runnable start) throws IOException {
        locked(files, gate, () -> {
            String revision = store.publish(vanilla, cancel, progress); gate.check();
            File marker = new File(files, "mods-boot-in-progress"), ready = new File(files, "mods-boot-ok");
            Files.deleteIfExists(ready.toPath());
            String plan = ModFiles.text(new File(store.root, "active.txt"), 1 << 20);
            if (!vanilla && plan.indexOf('\n') != plan.length() - 1) ModFiles.atomic(marker, plan); else Files.deleteIfExists(marker.toPath());
            File last = new File(files, "mods-last-launch"); String before = last.exists() ? ModFiles.text(last, 128) : null;
            ModFiles.atomic(last, revision + "\n");
            try { GameLock.start(files, time, pid, start); }
            catch (IOException | RuntimeException failed) {
                Files.deleteIfExists(marker.toPath());
                if (before == null) Files.deleteIfExists(last.toPath()); else ModFiles.atomic(last, before);
                throw failed;
            }
            return null;
        });
    }
    /** A stopped/force-closed boot is not a diagnosis of a mod defect. Never changes desired mod settings. */
    static boolean interrupted(File files) {
        File marker = new File(files, "mods-boot-in-progress"); if (!marker.exists()) return false;
        try {
            File ready = new File(files, "mods-boot-ok");
            if (ready.exists() && ModFiles.text(ready, 64).equals("TOTKMODS1\n")) { Files.delete(marker.toPath()); Files.delete(ready.toPath()); return false; }
        } catch (IOException unavailable) { return true; }
        return true;
    }
    static boolean pending(File files, ModStore store, List<ModStore.Mod> mods) throws IOException {
        String text = store.plan(mods, false); String revision = text.substring(0, text.indexOf('\n')); revision = revision.substring(revision.lastIndexOf('\t') + 1);
        File last = new File(files, "mods-last-launch"); return !last.isFile() || !ModFiles.text(last, 128).trim().equals(revision);
    }
    private ModLaunch() { }
}
