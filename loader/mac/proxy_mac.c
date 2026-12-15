/*
 * Defilade_zh macOS loader (libgodotsteam dylib proxy).
 *
 * Godot looks for a GDExtension library in Contents/MacOS/ before Contents/Frameworks/
 * (platform/macos/os_macos.mm, OS_MacOS::open_dynamic_library). Installed as
 * Defilade.app/Contents/MacOS/libgodotsteam.macos.template_release.universal.dylib, this
 * library forwards godotsteam_init to the untouched original in ../Frameworks/ and, when
 * defilade_zh/ sits next to Defilade.app, clears the Sentry DSN at CORE level and
 * registers autoload_prepend/DefiladeZh at SCENE level. No game file is modified or renamed.
 *
 * The GDExtension glue mirrors loader/win/hid_proxy.c; keep the two in step.
 * Build: loader/mac/build_mac.sh (Universal 2, macOS 11+).
 */
#include <dlfcn.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "gdextension_interface.h"

#define DEFILADE_ZH_LOADER_VERSION 100
#define EXPORT __attribute__((visibility("default")))

/* Exported marker so the installer can reliably identify our dylib. */
EXPORT uint32_t defilade_zh_loader_version(void) {
    return DEFILADE_ZH_LOADER_VERSION;
}

static const char *g_log_path = NULL;

static void log_line(const char *msg) {
    if (!g_log_path) return;
    FILE *f = fopen(g_log_path, "a");
    if (f) {
        fprintf(f, "%s\n", msg);
        fclose(f);
    }
}

/* Loader configuration parsed from defilade_zh/config.cfg */
static char g_boot_autoload[PATH_MAX + 2] = { 0 };
static int g_disable_sentry = 1;

static void parse_config(const char *cfg_path, int *out_lang_en, int *out_disable_sentry) {
    *out_lang_en = 0;
    *out_disable_sentry = 1;
    FILE *f = fopen(cfg_path, "rb");
    if (!f) return;
    char buf[4096];
    size_t got = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[got] = '\0';

    for (char *line = buf; line && *line; ) {
        char *next = strchr(line, '\n');
        while (*line == ' ' || *line == '\t' || *line == '\r') line++;
        if (strncmp(line, "lang", 4) == 0 && (line[4] == ' ' || line[4] == '\t' || line[4] == '=')) {
            char *eq = strchr(line, '=');
            if (eq) {
                eq++;
                while (*eq == ' ' || *eq == '\t' || *eq == '"') eq++;
                if (strncmp(eq, "en", 2) == 0 &&
                    (eq[2] == '"' || eq[2] == ' ' || eq[2] == '\t' || eq[2] == '\r' || eq[2] == '\n' || eq[2] == ';' || eq[2] == '\0')) {
                    *out_lang_en = 1;
                }
            }
        } else if (strncmp(line, "disable_sentry", 14) == 0) {
            char *eq = strchr(line, '=');
            if (eq) {
                eq++;
                while (*eq == ' ' || *eq == '\t') eq++;
                if (strncmp(eq, "false", 5) == 0) {
                    *out_disable_sentry = 0;
                }
            }
        }
        line = next ? next + 1 : NULL;
    }
}

/* Active only when <game folder>/defilade_zh/bootstrap.gd exists and config.cfg does not say lang=en. */
static int init_paths(const char *macos_dir) {
    char path[PATH_MAX], mod[PATH_MAX];
    snprintf(path, sizeof(path), "%s/../../../defilade_zh", macos_dir);
    if (!realpath(path, mod)) {
        log_line("defilade_zh/ missing: loader inactive");
        return 0;
    }
    snprintf(path, sizeof(path), "%s/bootstrap.gd", mod);
    if (access(path, R_OK) != 0) {
        log_line("bootstrap.gd missing: loader inactive");
        return 0;
    }
    snprintf(g_boot_autoload, sizeof(g_boot_autoload), "*%s", path);

    int lang_en = 0;
    snprintf(path, sizeof(path), "%s/config.cfg", mod);
    parse_config(path, &lang_en, &g_disable_sentry);

    /* Always activate when DEFILADE_ZH_MODE is explicitly set (e.g. dump mode). */
    const char *mode = getenv("DEFILADE_ZH_MODE");
    if (lang_en && !(mode && *mode)) {
        log_line("config lang=en: loader inactive");
        return 0;
    }
    log_line("loader active");
    return 1;
}

/* GDExtension ProjectSettings injection helpers */
static GDExtensionInterfaceGetProcAddress g_gp = NULL;
static int g_core_done = 0;
static int g_scene_done = 0;

static void make_string_name(GDExtStringNameBuf *dst, const char *utf8) {
    GDExtensionInterfaceStringNameNewWithUtf8Chars sn_utf8 =
        (GDExtensionInterfaceStringNameNewWithUtf8Chars)g_gp("string_name_new_with_utf8_chars");
    if (sn_utf8) {
        sn_utf8(dst, utf8);
        return;
    }
    GDExtensionInterfaceStringNameNewWithLatin1Chars sn_l1 =
        (GDExtensionInterfaceStringNameNewWithLatin1Chars)g_gp("string_name_new_with_latin1_chars");
    if (sn_l1) sn_l1(dst, utf8, 0);
}

static void call_project_set_setting(const char *key, const char *str_val, double float_val, int is_float) {
    if (!g_gp) return;
    GDExtensionInterfaceStringNewWithUtf8Chars s_new =
        (GDExtensionInterfaceStringNewWithUtf8Chars)g_gp("string_new_with_utf8_chars");
    GDExtensionInterfaceGlobalGetSingleton get_single =
        (GDExtensionInterfaceGlobalGetSingleton)g_gp("global_get_singleton");
    GDExtensionInterfaceGetVariantFromTypeConstructor vctor =
        (GDExtensionInterfaceGetVariantFromTypeConstructor)g_gp("get_variant_from_type_constructor");
    GDExtensionInterfaceVariantCall vcall =
        (GDExtensionInterfaceVariantCall)g_gp("variant_call");
    GDExtensionInterfaceVariantDestroy vdest =
        (GDExtensionInterfaceVariantDestroy)g_gp("variant_destroy");
    GDExtensionInterfaceVariantGetPtrDestructor ptr_dest =
        (GDExtensionInterfaceVariantGetPtrDestructor)g_gp("variant_get_ptr_destructor");
    if (!s_new || !get_single || !vctor || !vcall || !vdest) return;

    GDExtStringNameBuf cls = { { 0 } }, method = { { 0 } };
    GDExtStringBuf k = { { 0 } }, v = { { 0 } };
    GDExtVariantBuf self = { { 0 } }, vk = { { 0 } }, vv = { { 0 } }, ret = { { 0 } };
    GDExtensionCallError err = { GDEXTENSION_CALL_OK, 0, 0 };

    make_string_name(&cls, "ProjectSettings");
    GDExtensionObjectPtr ps = get_single(&cls);
    if (ps) {
        make_string_name(&method, "set_setting");
        vctor(GDEXTENSION_VARIANT_TYPE_OBJECT)(&self, &ps);

        s_new(&k, key);
        vctor(GDEXTENSION_VARIANT_TYPE_STRING)(&vk, &k);

        if (is_float) {
            vctor(GDEXTENSION_VARIANT_TYPE_FLOAT)(&vv, &float_val);
        } else {
            s_new(&v, str_val ? str_val : "");
            vctor(GDEXTENSION_VARIANT_TYPE_STRING)(&vv, &v);
        }

        GDExtensionConstVariantPtr args[2] = { &vk, &vv };
        vcall(&self, &method, args, 2, &ret, &err);

        vdest(&ret);
        vdest(&vk);
        vdest(&vv);
        vdest(&self);

        if (ptr_dest) {
            GDExtensionPtrDestructor str_dtor = ptr_dest(GDEXTENSION_VARIANT_TYPE_STRING);
            GDExtensionPtrDestructor sn_dtor = ptr_dest(GDEXTENSION_VARIANT_TYPE_STRING_NAME);
            if (str_dtor) {
                str_dtor(&k);
                if (!is_float) str_dtor(&v);
            }
            if (sn_dtor) {
                sn_dtor(&method);
                sn_dtor(&cls);
            }
        }
    } else if (ptr_dest) {
        GDExtensionPtrDestructor sn_dtor = ptr_dest(GDEXTENSION_VARIANT_TYPE_STRING_NAME);
        if (sn_dtor) sn_dtor(&cls);
    }
}

static void (*g_real_init)(void *, GDExtensionInitializationLevel) = NULL;
static void (*g_real_deinit)(void *, GDExtensionInitializationLevel) = NULL;
static void *g_real_ud = NULL;

static void wrap_init(void *ud, GDExtensionInitializationLevel level) {
    (void)ud;
    if (!g_core_done && level == GDEXTENSION_INITIALIZATION_CORE) {
        g_core_done = 1;
        if (g_disable_sentry) {
            call_project_set_setting("sentry/options/dsn", "", 0.0, 0);
            call_project_set_setting("sentry/options/sample_rate", NULL, 0.0, 1);
            log_line("core: cleared sentry dsn and sample_rate");
        }
    }
    if (!g_scene_done && level == GDEXTENSION_INITIALIZATION_SCENE) {
        g_scene_done = 1;
        /* Run before TiltShift caches the full game's UI scripts, as on Windows. */
        call_project_set_setting("autoload_prepend/DefiladeZh", g_boot_autoload, 0.0, 0);
        log_line("scene: registered autoload_prepend/DefiladeZh");
    }
    if (g_real_init) g_real_init(g_real_ud, level);
}

static void wrap_deinit(void *ud, GDExtensionInitializationLevel level) {
    (void)ud;
    if (g_real_deinit) g_real_deinit(g_real_ud, level);
}

EXPORT GDExtensionBool godotsteam_init(
    GDExtensionInterfaceGetProcAddress gp,
    GDExtensionClassLibraryPtr lib,
    GDExtensionInitialization *r
) {
    const char *lp = getenv("DEFILADE_ZH_LOADER_LOG");
    g_log_path = (lp && *lp) ? lp : NULL;

    Dl_info info;
    const char *name;
    if (!dladdr((void *)godotsteam_init, &info) || !info.dli_fname || !(name = strrchr(info.dli_fname, '/'))) return 0;
    char macos_dir[PATH_MAX], real_path[PATH_MAX];
    snprintf(macos_dir, sizeof(macos_dir), "%.*s", (int)(name - info.dli_fname), info.dli_fname);
    snprintf(real_path, sizeof(real_path), "%s/../Frameworks%s", macos_dir, name);

    /* Godot does not fall back to Frameworks/ once this file exists, so the original must always be reached. */
    void *h = dlopen(real_path, RTLD_NOW | RTLD_LOCAL);
    GDExtensionInitializationFunction real_entry =
        h ? (GDExtensionInitializationFunction)dlsym(h, "godotsteam_init") : NULL;
    if (!real_entry || real_entry == godotsteam_init) {
        log_line("original libgodotsteam in ../Frameworks not loadable");
        return 0;
    }
    log_line("intercepted godotsteam_init");
    if (!init_paths(macos_dir)) return real_entry(gp, lib, r);

    g_gp = gp;
    GDExtensionBool ok = real_entry(gp, lib, r);
    if (ok && r) {
        g_real_init = r->initialize;
        g_real_deinit = r->deinitialize;
        g_real_ud = r->userdata;
        if (r->minimum_initialization_level > GDEXTENSION_INITIALIZATION_CORE) {
            r->minimum_initialization_level = GDEXTENSION_INITIALIZATION_CORE;
        }
        r->initialize = wrap_init;
        r->deinitialize = wrap_deinit;
        r->userdata = NULL;
    }
    return ok;
}
