/*
 * Defilade_zh macOS loader (libgodotsteam dylib proxy skeleton).
 *
 * Status: CROSS-PLATFORM SKELETON — gated behind real Mac verification.
 * Not published in official releases until verified on an Apple Silicon Mac.
 *
 * Build on macOS (Universal 2):
 *   clang -dynamiclib -O2 -Wall -Wextra -arch arm64 -arch x86_64 \
 *     -I../include proxy_mac.c -o ../../dist/libgodotsteam.macos.dylib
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

__attribute__((visibility("default")))
uint32_t defilade_zh_loader_version(void) {
    return DEFILADE_ZH_LOADER_VERSION;
}

static GDExtensionInitialization g_real = { 0 };
static GDExtensionInterfaceGetProcAddress g_gp = NULL;
static char g_boot_autoload[PATH_MAX + 64] = { 0 };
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
    }
}

static void wrap_init(void *ud, GDExtensionInitializationLevel level) {
    (void)ud;
    if (!g_core_done && level == GDEXTENSION_INITIALIZATION_CORE) {
        g_core_done = 1;
        call_project_set_setting("sentry/options/dsn", "", 0.0, 0);
        call_project_set_setting("sentry/options/sample_rate", NULL, 0.0, 1);
    }
    if (!g_scene_done && level == GDEXTENSION_INITIALIZATION_SCENE && g_boot_autoload[0]) {
        g_scene_done = 1;
        call_project_set_setting("autoload/DefiladeZh", g_boot_autoload, 0.0, 0);
    }
    if (g_real.initialize) g_real.initialize(g_real.userdata, level);
}

static void wrap_deinit(void *ud, GDExtensionInitializationLevel level) {
    (void)ud;
    if (g_real.deinitialize) g_real.deinitialize(g_real.userdata, level);
}

__attribute__((visibility("default")))
GDExtensionBool godotsteam_init(
    GDExtensionInterfaceGetProcAddress p_gp,
    GDExtensionClassLibraryPtr p_lib,
    GDExtensionInitialization *r_init
) {
    g_gp = p_gp;

    Dl_info info;
    if (!dladdr((void *)godotsteam_init, &info) || !info.dli_fname) return 0;

    char orig_path[PATH_MAX];
    snprintf(orig_path, sizeof(orig_path), "%s.orig", info.dli_fname);

    /* Locate ../MacOS/defilade_zh/bootstrap.gd relative to Contents/Frameworks/<dylib> */
    char dir[PATH_MAX];
    strncpy(dir, info.dli_fname, sizeof(dir) - 1);
    dir[sizeof(dir) - 1] = '\0';
    char *slash = strrchr(dir, '/');
    if (slash) {
        *slash = '\0';
        char cand[PATH_MAX];
        snprintf(cand, sizeof(cand), "%s/../MacOS/defilade_zh/bootstrap.gd", dir);
        if (access(cand, R_OK) == 0) {
            snprintf(g_boot_autoload, sizeof(g_boot_autoload), "*%s", cand);
        }
    }

    void *h = dlopen(orig_path, RTLD_NOW | RTLD_LOCAL);
    if (!h) return 0;
    GDExtensionInitializationFunction real_fn =
        (GDExtensionInitializationFunction)dlsym(h, "godotsteam_init");
    if (!real_fn) return 0;

    GDExtensionBool ok = real_fn(p_gp, p_lib, &g_real);
    if (!ok) return 0;

    *r_init = g_real;
    if (r_init->minimum_initialization_level > GDEXTENSION_INITIALIZATION_CORE) {
        r_init->minimum_initialization_level = GDEXTENSION_INITIALIZATION_CORE;
    }
    r_init->userdata = NULL;
    r_init->initialize = wrap_init;
    r_init->deinitialize = wrap_deinit;
    return ok;
}
