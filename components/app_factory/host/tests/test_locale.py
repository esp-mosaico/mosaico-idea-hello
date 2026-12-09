"""Verify Vibe Mode preference inheritance and complete bilingual copy."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
from _support import component_includes, cases
import re
import subprocess
import tempfile


NVS_TEST = r'''
#include "factory_locale.h"
#include "nvs.h"
#include <assert.h>
#include <stdbool.h>
#include <string.h>
static bool initialized = true, has_preference, has_marker, has_legacy, writable, marker_pending;
static uint32_t preference, marker, pending, pending_marker;
static uint8_t legacy;
static int opens, closes, set_error, marker_error, commit_error, commits, marker_writes;
static bool erase_preference, erase_legacy;
static int legacy_erase_error, preference_erase_error, commit_fail_handle;
int nvs_flash_init_partition(const char *partition) {
    assert(!strcmp(partition, "sysmeta")); return initialized ? ESP_OK : -1;
}
int nvs_open_from_partition(const char *partition, const char *space, int mode, nvs_handle_t *handle) {
    assert(initialized && !strcmp(partition, "sysmeta"));
    if (mode == NVS_READWRITE) {
        if (!writable) return -2;
        if (!strcmp(space, "vibe_prefs")) *handle = 3;
        else { assert(!strcmp(space, "settings")); *handle = 4; }
        ++opens; return ESP_OK;
    }
    assert(mode == NVS_READONLY);
    if (!strcmp(space, "vibe_prefs")) { if (!has_preference && !has_marker) return -1; *handle = 1; }
    else { assert(!strcmp(space, "settings")); if (!has_legacy) return -1; *handle = 2; }
    ++opens; return ESP_OK;
}
int nvs_get_u32(nvs_handle_t handle, const char *key, uint32_t *value) {
    assert(handle == 1);
    if (!strcmp(key, "lang")) { if (!has_preference) return -1; *value = preference; return ESP_OK; }
    assert(!strcmp(key, "onboarding")); if (!has_marker) return -1; *value = marker; return ESP_OK;
}
int nvs_get_u8(nvs_handle_t handle, const char *key, uint8_t *value) {
    assert(handle == 2 && !strcmp(key, "language")); *value = legacy; return ESP_OK;
}
int nvs_set_u32(nvs_handle_t handle, const char *key, uint32_t value) {
    assert(handle == 3);
    if (!strcmp(key, "onboarding")) {
        assert(!marker_pending && ((value == 1 && pending) || (value == 0 && !pending)));
        if (marker_error) return marker_error;
        pending_marker = value; marker_pending = true; marker = value; has_marker = true; ++marker_writes;
        return ESP_OK;
    }
    assert(!strcmp(key, "lang") && (value == 1 || value == 2) && !marker_pending);
    if (set_error) return set_error;
    pending = value; preference = value; has_preference = true; return ESP_OK;
}
int nvs_erase_key(nvs_handle_t handle, const char *key) {
    if (handle == 4) {
        assert(!strcmp(key, "language"));
        if (legacy_erase_error) return legacy_erase_error;
        if (!has_legacy) return ESP_ERR_NVS_NOT_FOUND;
        erase_legacy = true; has_legacy = false;
    } else {
        assert(handle == 3 && !strcmp(key, "lang"));
        if (preference_erase_error) return preference_erase_error;
        if (!has_preference) return ESP_ERR_NVS_NOT_FOUND;
        erase_preference = true; has_preference = false;
    }
    return ESP_OK;
}
int nvs_commit(nvs_handle_t handle) {
    assert(handle == 3 || handle == 4);
    if (commit_error && (!commit_fail_handle || handle == commit_fail_handle)) return commit_error;
    /* NVS setters/erasures can persist before commit; close is not rollback. */
    ++commits;
    return ESP_OK;
}
void nvs_close(nvs_handle_t handle) {
    assert(handle >= 1 && handle <= 4); pending = 0; marker_pending = false;
    erase_preference = erase_legacy = false; ++closes;
}
static void expect(factory_language_t language, bool required) {
    bool reported = !required;
    assert(factory_locale_load(&reported) == language && reported == required);
    assert(factory_locale_load(NULL) == language); assert(opens == closes);
}
static void reset_store(void) {
    has_preference = has_marker = has_legacy = false; preference = marker = 0; legacy = 1;
}
int main(void) {
    /* Fresh or reset Vibe Mode: no language and no marker asks for a language. */
    expect(FACTORY_LANGUAGE_EN, true);
    has_legacy = true; legacy = 0; expect(FACTORY_LANGUAGE_ZH, false);
    legacy = 1; expect(FACTORY_LANGUAGE_EN, false);
    legacy = 255; expect(FACTORY_LANGUAGE_EN, true);
    has_preference = true; preference = 2; expect(FACTORY_LANGUAGE_ZH, false);
    legacy = 1; expect(FACTORY_LANGUAGE_ZH, false);
    preference = 1; legacy = 0; expect(FACTORY_LANGUAGE_EN, false);
    preference = 0; expect(FACTORY_LANGUAGE_ZH, false);
    preference = 3; expect(FACTORY_LANGUAGE_ZH, false);
    preference = UINT32_MAX; expect(FACTORY_LANGUAGE_ZH, false);
    has_legacy = false; expect(FACTORY_LANGUAGE_EN, true);
    initialized = false; preference = 2; expect(FACTORY_LANGUAGE_EN, false);
    /* Vibe Mode's stored marker: only LANGUAGE_REQUIRED without a language
     * opens the step; an invalid marker counts as absent. */
    initialized = true; reset_store(); has_marker = true;
    marker = 0; expect(FACTORY_LANGUAGE_EN, true);
    marker = 1; expect(FACTORY_LANGUAGE_EN, false);
    marker = 2; expect(FACTORY_LANGUAGE_EN, false);
    marker = 7; expect(FACTORY_LANGUAGE_EN, true);
    marker = 0; has_preference = true; preference = 2; expect(FACTORY_LANGUAGE_ZH, false);
    marker = 0; has_preference = false; has_legacy = true; legacy = 0; expect(FACTORY_LANGUAGE_ZH, false);
    /* Vibe Mode's VIBE_SETTINGS_LANGUAGE: typed key, 1=EN/2=ZH, and the
     * LANGUAGE_REQUIRED -> WIFI_REQUIRED step in the same commit. */
    reset_store(); writable = true;
    assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == ESP_OK && preference == 2 && commits == 1);
    assert(has_marker && marker == 1 && marker_writes == 1);
    expect(FACTORY_LANGUAGE_ZH, false);
    assert(factory_locale_save(FACTORY_LANGUAGE_EN) == ESP_OK && preference == 1 && commits == 2);
    assert(marker == 1 && marker_writes == 1);
    expect(FACTORY_LANGUAGE_EN, false);
    marker = 2; assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == ESP_OK && marker == 2 && marker_writes == 1);
    marker = 0; assert(factory_locale_save(FACTORY_LANGUAGE_EN) == ESP_OK && marker == 1 && marker_writes == 2);
    reset_store(); has_legacy = true; legacy = 1;
    assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == ESP_OK && preference == 2 && !has_marker);
    assert(marker_writes == 2 && commits == 5 && legacy == 1);
    /* Report partial writes without assuming multi-key NVS rollback. */
    reset_store();
    set_error = -3; assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == -3);
    assert(!has_preference && !has_marker);
    set_error = 0; marker_error = -5; assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == -5);
    assert(has_preference && preference == 2 && !has_marker);
    reset_store();
    marker_error = 0; commit_error = -4; assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == -4);
    assert(has_preference && preference == 2 && has_marker && marker == 1);
    reset_store();
    commit_error = 0; writable = false; assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == -2);
    assert(!has_preference && !has_marker && commits == 5 && marker_writes == 3);
    expect(FACTORY_LANGUAGE_EN, true);
    assert(opens == closes);
    /* Successful IDEA completion removes both preference generations and
     * overrides DONE/WIFI_REQUIRED. Repeating it is safe with missing keys. */
    writable = true; reset_store();
    has_preference = has_marker = has_legacy = true; preference = 2; marker = 2; legacy = 0;
    const int before_reset = commits;
    assert(factory_locale_reset_selection() == ESP_OK);
    assert(commits == before_reset + 2);
    assert(!has_preference && !has_legacy && has_marker && marker == 0);
    expect(FACTORY_LANGUAGE_EN, true);
    assert(factory_locale_reset_selection() == ESP_OK);
    expect(FACTORY_LANGUAGE_EN, true);
    assert(factory_locale_save(FACTORY_LANGUAGE_ZH) == ESP_OK);
    expect(FACTORY_LANGUAGE_ZH, false);
    /* Failed legacy cleanup must not clear the typed choice. Later reset
     * errors are reported, and an ordinary retry completes the marker. */
    has_legacy = true; legacy = 0; marker = 2;
    legacy_erase_error = -11;
    assert(factory_locale_reset_selection() == -11 && has_preference && marker == 2);
    legacy_erase_error = 0; preference_erase_error = -12;
    assert(factory_locale_reset_selection() == -12 && has_preference && marker == 2);
    preference_erase_error = 0; marker_error = -5;
    assert(factory_locale_reset_selection() == -5);
    assert(!has_preference && !has_legacy && marker == 2);
    marker_error = 0; commit_error = -4; commit_fail_handle = 3;
    assert(factory_locale_reset_selection() == -4);
    assert(!has_preference && !has_legacy && marker == 0);
    commit_error = commit_fail_handle = 0; writable = false;
    assert(factory_locale_reset_selection() == -2);
    writable = true;
    assert(factory_locale_reset_selection() == ESP_OK);
    expect(FACTORY_LANGUAGE_EN, true);
    assert(opens == closes);
    return 0;
}
'''
# Language names and Vibe Mode's bilingual first-run lines stay in their own
# script in every interface language.
UNTRANSLATED = {"简体中文", "选择语言", "之后可在「设置」里更改。"}


def main():
    component = Path(__file__).resolve().parents[2]
    catalog = json.loads((component / "ui/locales/strings.json").read_text())
    needed = set()
    scene = json.loads((component / "ui/main.json").read_text())
    needed.update(obj.get("text", "") for obj in scene["objects"])
    for file in (component / "app_factory.c", component / "factory_eeprom_profiles.c", component / "factory_identity.h"):
        needed.update(json.loads(literal) for literal in re.findall(r'"(?:\\.|[^"\\])*"', file.read_text()))
    needed = {value for value in needed if re.search(r"[\u3400-\u9fff]", value)}
    assert UNTRANSLATED <= needed and not UNTRANSLATED & catalog.keys(), "Endonyms and bilingual lines must render untranslated"
    needed -= UNTRANSLATED
    assert not needed - catalog.keys(), sorted(needed - catalog.keys())
    for source, english in catalog.items():
        assert english and not re.search(r"[\u3400-\u9fff]", english), source
        assert re.findall(r"%[a-zA-Z]", source) == re.findall(r"%[a-zA-Z]", english), source
    fonts = component / "ui/fonts"
    font_manifest = json.loads((fonts / "FactoryUI-manifest.json").read_text())
    required = {c for value in needed | UNTRANSLATED | set(catalog) | set(catalog.values()) for c in value if not c.isspace()}
    for font in font_manifest["fonts"]:
        assert hashlib.sha256((fonts / font["file"]).read_bytes()).hexdigest() == font["sha256"], font["file"]
        missing = required - set(font["characters"])
        assert not missing, (font["file"], "Missing UI glyphs", "".join(sorted(missing)))
    with tempfile.TemporaryDirectory(prefix="factory-locale-") as temporary:
        root = Path(temporary)
        compiler = os.environ.get("CC", "cc")
        flags = [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I" + str(component), *component_includes()]
        library = root / "locale.dylib"
        subprocess.run(flags + ["-shared", "-fPIC", str(component / "factory_locale.c"), "-o", str(library)], check=True)
        locale = ctypes.CDLL(str(library))
        locale.factory_locale_text.argtypes = [ctypes.c_int, ctypes.c_char_p]
        locale.factory_locale_text.restype = ctypes.c_char_p
        for source, english in catalog.items():
            assert locale.factory_locale_text(0, source.encode()).decode() == source
            assert locale.factory_locale_text(1, source.encode()).decode() == english
        assert locale.factory_locale_text(1, b"device.txt") == b"device.txt"
        locale.factory_locale_load.argtypes = [ctypes.POINTER(ctypes.c_bool)]
        required = ctypes.c_bool()
        for fixture, expected, pending in (("zh", 0, False), ("zh-CN", 0, False), ("en", 1, False),
                                           ("en-US", 1, False), ("invalid", 1, False), ("none", 1, True)):
            os.environ["FACTORY_SIM_LANGUAGE"] = fixture
            required.value = not pending
            assert locale.factory_locale_load(ctypes.byref(required)) == expected and required.value == pending
            assert locale.factory_locale_load(None) == expected
        os.environ.pop("FACTORY_SIM_LANGUAGE", None)
        assert locale.factory_locale_load(ctypes.byref(required)) == 1 and not required.value
        assert locale.factory_locale_save(0) == 0
        os.environ["FACTORY_SIM_LANGUAGE_ERROR"] = "1"
        assert locale.factory_locale_save(1) != 0
        os.environ.pop("FACTORY_SIM_LANGUAGE_ERROR")
        os.environ['FACTORY_SIM_LANGUAGE'] = 'zh'
        os.environ['FACTORY_SIM_LANGUAGE_RESET_ERROR'] = '1'
        assert locale.factory_locale_reset_selection() != 0
        assert locale.factory_locale_load(ctypes.byref(required)) == 0 and not required.value
        os.environ.pop('FACTORY_SIM_LANGUAGE_RESET_ERROR')
        assert locale.factory_locale_reset_selection() == 0
        assert locale.factory_locale_load(ctypes.byref(required)) == 1 and required.value
        assert locale.factory_locale_save(0) == 0
        assert locale.factory_locale_load(ctypes.byref(required)) == 0 and not required.value
        os.environ.pop('FACTORY_SIM_LANGUAGE')
        (root / "nvs.h").write_text(
            "#pragma once\n#include <stdint.h>\ntypedef int nvs_handle_t; typedef int esp_err_t;\n"
            "#define ESP_OK 0\n#define ESP_ERR_NVS_NOT_FOUND -6\n#define NVS_READONLY 7\n#define NVS_READWRITE 8\n"
            "int nvs_open_from_partition(const char*,const char*,int,nvs_handle_t*);\n"
            "int nvs_get_u32(nvs_handle_t,const char*,uint32_t*);\n"
            "int nvs_get_u8(nvs_handle_t,const char*,uint8_t*);\n"
            "int nvs_set_u32(nvs_handle_t,const char*,uint32_t);\nint nvs_commit(nvs_handle_t);\n"
            "int nvs_erase_key(nvs_handle_t,const char*);\n"
            "void nvs_close(nvs_handle_t);\n"
        )
        (root / "nvs_flash.h").write_text("int nvs_flash_init_partition(const char*);\n")
        test = root / "nvs_test.c"
        test.write_text(NVS_TEST)
        executable = root / "nvs-test"
        source = (component / 'factory_locale.c').read_text()
        controls = (
            ('keep-legacy', source.replace('nvs_erase_key(handle, "language")', 'ESP_OK')),
            ('keep-typed', source.replace('nvs_erase_key(handle, "lang")', 'ESP_OK')),
            ('keep-done-marker', source.replace('nvs_set_u32(handle, "onboarding", ONBOARDING_LANGUAGE_REQUIRED)', 'ESP_OK')),
        )
        production = root / 'locale.c'
        for label, candidate in cases(('production', source), controls=controls):
            assert label == 'production' or candidate != source, label
            production.write_text(candidate)
            subprocess.run(flags + ["-DESP_PLATFORM", "-I" + str(root), str(production), str(test), "-o", str(executable)], check=True)
            result = subprocess.run([str(executable)], capture_output=True, text=True)
            assert (result.returncode == 0) == (label == 'production'), (label, result.stdout, result.stderr)
    print(f"Locale contract: PASS ({len(catalog)} translations, format/coverage checks, Vibe preference/legacy/default/error inheritance; first-run language step and onboarding marker; Vibe-typed save, no legacy write)")


if __name__ == "__main__":
    main()
