package com.aure.totk.setup;

import java.io.File;
import java.io.IOException;
import java.util.Map;

/** Injectable boundary: host tests pass ModStore.Native doubles and never load the Android library. */
final class ModNative implements ModStore.Native {
    private static Map<String, Object> response(String json) throws IOException { return ModFiles.object(ModFiles.parse(json)); }
    @Override public Map<String, Object> preflight(File game, File plan) throws IOException {
        try { return response(NativeSetup.modsPreflight(ModFiles.json(ModFiles.map("gameDir", game.getPath(), "plan", plan.getPath())))); }
        catch (LinkageError unavailable) { throw new IOException("Mod validation library is unavailable", unavailable); }
    }
    @Override public Map<String, Object> inspect(File game, File patch) throws IOException {
        try { return response(NativeSetup.modsInspectPatch(ModFiles.json(ModFiles.map("gameDir", game.getPath(), "file", patch.getPath())))); }
        catch (LinkageError unavailable) { throw new IOException("Patch inspection library is unavailable", unavailable); }
    }
    @Override public void prepare(File game, ModFiles.Cancel cancel, ModFiles.Progress progress) throws IOException {
        cancel.check(); cancel.signal(NativeSetup::cancel);
        try {
            Map<String, Object> result = response(NativeSetup.modsPrepareSafety(ModFiles.json(ModFiles.map("gameDir", game.getPath())),
                    (stage, done, total, detail) -> progress.update("Preparing code-patch safety", done, 0, detail)));
            cancel.check(); if (!Boolean.TRUE.equals(result.get("ok"))) throw new ModFiles.Invalid("safety", ModFiles.json(result));
        } catch (LinkageError unavailable) { throw new IOException("Code-patch preparation library is unavailable", unavailable); }
        finally { cancel.signal(null); }
    }
}
