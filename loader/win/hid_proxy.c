/*
 * Defilade_zh Windows loader (hid.dll proxy).
 *
 * Forwards all 47 System32\hid.dll exports untouched and patches the host
 * process IAT for KERNEL32.dll!GetProcAddress to wrap godotsteam_init
 * (and sentry_gdextension_init as fallback). Registers autoload_prepend/DefiladeZh
 * at GDEXTENSION_INITIALIZATION_SCENE without modifying any game files.
 *
 * Build (MSVC x64, zero external CRT DLL dependencies):
 *   ml64 /nologo /c hid_stubs.asm
 *   cl /nologo /LD /O2 /MT /W4 /I..\include hid_proxy.c hid_stubs.obj /link /DEF:hid.def /OUT:..\..\dist\hid.dll
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>
#include "gdextension_interface.h"

#define DEFILADE_ZH_LOADER_VERSION 100

/* Exported marker so installer/uninstaller can reliably identify our DLL. */
__declspec(dllexport) uint32_t defilade_zh_loader_version(void) {
    return DEFILADE_ZH_LOADER_VERSION;
}

/* 47 forwarded function pointers defined in hid_stubs.asm */
#define HID_EXPORTS(X) \
    X(HidD_FlushQueue) X(HidD_FreePreparsedData) X(HidD_GetAttributes) \
    X(HidD_GetConfiguration) X(HidD_GetFeature) X(HidD_GetHidGuid) \
    X(HidD_GetIndexedString) X(HidD_GetInputReport) X(HidD_GetManufacturerString) \
    X(HidD_GetMsGenreDescriptor) X(HidD_GetNumInputBuffers) X(HidD_GetPhysicalDescriptor) \
    X(HidD_GetPreparsedData) X(HidD_GetProductString) X(HidD_GetSerialNumberString) \
    X(HidD_Hello) X(HidD_SetConfiguration) X(HidD_SetFeature) \
    X(HidD_SetNumInputBuffers) X(HidD_SetOutputReport) X(HidP_GetButtonArray) \
    X(HidP_GetButtonCaps) X(HidP_GetCaps) X(HidP_GetData) \
    X(HidP_GetExtendedAttributes) X(HidP_GetLinkCollectionNodes) X(HidP_GetScaledUsageValue) \
    X(HidP_GetSpecificButtonCaps) X(HidP_GetSpecificValueCaps) X(HidP_GetUsageValue) \
    X(HidP_GetUsageValueArray) X(HidP_GetUsages) X(HidP_GetUsagesEx) \
    X(HidP_GetValueCaps) X(HidP_GetVersionInternal) X(HidP_InitializeReportForID) \
    X(HidP_MaxDataListLength) X(HidP_MaxUsageListLength) X(HidP_SetButtonArray) \
    X(HidP_SetData) X(HidP_SetScaledUsageValue) X(HidP_SetUsageValue) \
    X(HidP_SetUsageValueArray) X(HidP_SetUsages) X(HidP_TranslateUsagesToI8042ScanCodes) \
    X(HidP_UnsetUsages) X(HidP_UsageListDifference)

#define DECL_EXTERN(name) extern void *p_##name;
HID_EXPORTS(DECL_EXTERN)
#undef DECL_EXTERN

typedef struct {
    const char *name;
    void **slot;
} FwdEntry;

static const FwdEntry g_fwds[] = {
#define ENTRY(name) { #name, &p_##name },
    HID_EXPORTS(ENTRY)
#undef ENTRY
};

static wchar_t g_log_path[MAX_PATH] = { 0 };

static void log_line(const char *msg) {
    if (!g_log_path[0]) return;
    HANDLE f = CreateFileW(
        g_log_path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL
    );
    if (f != INVALID_HANDLE_VALUE) {
        DWORD written = 0;
        WriteFile(f, msg, (DWORD)strlen(msg), &written, NULL);
        WriteFile(f, "\r\n", 2, &written, NULL);
        CloseHandle(f);
    }
}

static void load_real_hid(void) {
    wchar_t sys[MAX_PATH];
    UINT n = GetSystemDirectoryW(sys, MAX_PATH);
    if (n == 0 || n > MAX_PATH - 12) return;
    wcscat_s(sys, MAX_PATH, L"\\hid.dll");
    HMODULE h = LoadLibraryW(sys);
    if (!h) {
        log_line("load_real_hid: failed to load System32\\hid.dll");
        return;
    }
    for (size_t i = 0; i < sizeof(g_fwds) / sizeof(g_fwds[0]); i++) {
        *g_fwds[i].slot = (void *)GetProcAddress(h, g_fwds[i].name);
    }
}

/* Loader configuration parsed from defilade_zh/config.cfg */
static char g_boot_autoload[MAX_PATH * 3] = { 0 };
static int g_active = 0;
static int g_disable_sentry = 1;

static int parse_config(const wchar_t *cfg_path, int *out_lang_en, int *out_disable_sentry) {
    *out_lang_en = 0;
    *out_disable_sentry = 1;
    HANDLE f = CreateFileW(
        cfg_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL
    );
    if (f == INVALID_HANDLE_VALUE) return 0;

    char buf[4096];
    DWORD got = 0;
    BOOL ok = ReadFile(f, buf, sizeof(buf) - 1, &got, NULL);
    CloseHandle(f);
    if (!ok) return 0;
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
    return 1;
}

static void init_paths(HINSTANCE self) {
    DWORD env_len = GetEnvironmentVariableW(L"DEFILADE_ZH_LOADER_LOG", g_log_path, MAX_PATH);
    if (env_len == 0 || env_len >= MAX_PATH) g_log_path[0] = L'\0';

    wchar_t mod_dir[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(self, mod_dir, MAX_PATH * 2);
    if (n == 0 || n >= MAX_PATH * 2 - 64) return;
    wchar_t *slash = wcsrchr(mod_dir, L'\\');
    if (!slash) return;
    slash[1] = L'\0';

    wchar_t boot_w[MAX_PATH * 2];
    wchar_t cfg_w[MAX_PATH * 2];
    wcscpy_s(boot_w, MAX_PATH * 2, mod_dir);
    wcscat_s(boot_w, MAX_PATH * 2, L"defilade_zh\\bootstrap.gd");
    wcscpy_s(cfg_w, MAX_PATH * 2, mod_dir);
    wcscat_s(cfg_w, MAX_PATH * 2, L"defilade_zh\\config.cfg");

    if (GetFileAttributesW(boot_w) == INVALID_FILE_ATTRIBUTES) {
        log_line("bootstrap.gd missing: loader inactive");
        return;
    }

    int lang_en = 0;
    parse_config(cfg_w, &lang_en, &g_disable_sentry);

    /* Always activate when DEFILADE_ZH_MODE is explicitly set (e.g. dump mode). */
    wchar_t mode_buf[32];
    int force_mode = GetEnvironmentVariableW(L"DEFILADE_ZH_MODE", mode_buf, 32) > 0;
    if (lang_en && !force_mode) {
        log_line("config lang=en: loader inactive");
        return;
    }

    for (wchar_t *c = boot_w; *c; c++) {
        if (*c == L'\\') *c = L'/';
    }
    g_boot_autoload[0] = '*';
    if (WideCharToMultiByte(CP_UTF8, 0, boot_w, -1, g_boot_autoload + 1, (int)sizeof(g_boot_autoload) - 1, NULL, NULL) > 0) {
        g_active = 1;
        log_line("loader active");
    }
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

typedef struct {
    GDExtensionInitializationFunction real_entry;
    void (*real_init)(void *, GDExtensionInitializationLevel);
    void (*real_deinit)(void *, GDExtensionInitializationLevel);
    void *real_ud;
} ExtensionSlot;

static ExtensionSlot g_slots[2];

static void wrap_init(void *ud, GDExtensionInitializationLevel level) {
    ExtensionSlot *s = (ExtensionSlot *)ud;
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
        /* TiltShift preloads the UI scripts; mount translations before it runs. */
        call_project_set_setting("autoload_prepend/DefiladeZh", g_boot_autoload, 0.0, 0);
        log_line("scene: registered autoload_prepend/DefiladeZh");
    }
    if (s->real_init) s->real_init(s->real_ud, level);
}

static void wrap_deinit(void *ud, GDExtensionInitializationLevel level) {
    ExtensionSlot *s = (ExtensionSlot *)ud;
    if (s->real_deinit) s->real_deinit(s->real_ud, level);
}

static GDExtensionBool wrap_entry(
    ExtensionSlot *s,
    GDExtensionInterfaceGetProcAddress gp,
    GDExtensionClassLibraryPtr lib,
    GDExtensionInitialization *r
) {
    if (!g_gp) g_gp = gp;
    GDExtensionBool ok = s->real_entry(gp, lib, r);
    if (ok && r) {
        s->real_init = r->initialize;
        s->real_deinit = r->deinitialize;
        s->real_ud = r->userdata;
        if (r->minimum_initialization_level > GDEXTENSION_INITIALIZATION_CORE) {
            r->minimum_initialization_level = GDEXTENSION_INITIALIZATION_CORE;
        }
        r->initialize = wrap_init;
        r->deinitialize = wrap_deinit;
        r->userdata = s;
    }
    return ok;
}

static GDExtensionBool entry_slot0(GDExtensionInterfaceGetProcAddress g, GDExtensionClassLibraryPtr l, GDExtensionInitialization *r) {
    return wrap_entry(&g_slots[0], g, l, r);
}

static GDExtensionBool entry_slot1(GDExtensionInterfaceGetProcAddress g, GDExtensionClassLibraryPtr l, GDExtensionInitialization *r) {
    return wrap_entry(&g_slots[1], g, l, r);
}

typedef FARPROC (WINAPI *GetProcAddressFn)(HMODULE, LPCSTR);
static GetProcAddressFn g_real_gpa = NULL;

static FARPROC WINAPI hook_gpa(HMODULE mod, LPCSTR name) {
    FARPROC proc = g_real_gpa(mod, name);
    if (proc && g_active && ((uintptr_t)name >> 16) != 0) {
        int slot = -1;
        if (strcmp(name, "godotsteam_init") == 0) slot = 0;
        else if (strcmp(name, "sentry_gdextension_init") == 0) slot = 1;
        if (slot >= 0 && !g_slots[slot].real_entry) {
            g_slots[slot].real_entry = (GDExtensionInitializationFunction)proc;
            log_line(slot == 0 ? "intercepted godotsteam_init" : "intercepted sentry_gdextension_init");
            return (FARPROC)(slot == 0 ? entry_slot0 : entry_slot1);
        }
    }
    return proc;
}

static void hook_host_iat(void) {
    uint8_t *base = (uint8_t *)GetModuleHandleW(NULL);
    if (!base) return;
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)base;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE) return;
    IMAGE_DATA_DIRECTORY dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress) return;

    for (IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(base + dir.VirtualAddress); d->Name; d++) {
        const char *dll = (const char *)(base + d->Name);
        if (lstrcmpiA(dll, "KERNEL32.dll") != 0) continue;
        IMAGE_THUNK_DATA *names = (IMAGE_THUNK_DATA *)(base + (d->OriginalFirstThunk ? d->OriginalFirstThunk : d->FirstThunk));
        IMAGE_THUNK_DATA *iat = (IMAGE_THUNK_DATA *)(base + d->FirstThunk);
        for (; names->u1.AddressOfData; names++, iat++) {
            if (IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal)) continue;
            IMAGE_IMPORT_BY_NAME *ibn = (IMAGE_IMPORT_BY_NAME *)(base + names->u1.AddressOfData);
            if (strcmp((const char *)ibn->Name, "GetProcAddress") != 0) continue;
            DWORD old_prot = 0;
            if (VirtualProtect(&iat->u1.Function, sizeof(void *), PAGE_READWRITE, &old_prot)) {
                g_real_gpa = (GetProcAddressFn)iat->u1.Function;
                iat->u1.Function = (ULONG_PTR)hook_gpa;
                VirtualProtect(&iat->u1.Function, sizeof(void *), old_prot, &old_prot);
                log_line("patched KERNEL32!GetProcAddress IAT");
            }
            return;
        }
    }
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(self);
        load_real_hid();
        init_paths(self);
        if (g_active) hook_host_iat();
    }
    return TRUE;
}
