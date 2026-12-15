#!/usr/bin/env python3
"""Generate the native first-use scene from the approved C2/C3 composition."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "components/app_factory/ui"
BG, SURFACE, WHITE, ORANGE = "#0B0B0B", "#242424", "#F4F4F2", "#FF6439"
TEXT, DIM, INK = "#F3F3F3", "#B4B4B4", "#151515"
FONT, BOLD = "fonts/FactoryUI-Regular.otf", "fonts/FactoryUI-Bold.otf"
ASSETS = "assets/first_use/"
OBJECTS = []
CATALOG = json.loads((UI / "locales/strings.json").read_text())
# Language names and Vibe Mode's bilingual first-run lines stay in their own
# script in every interface language.
UNTRANSLATED = {"简体中文", "选择语言", "之后可在「设置」里更改。"}
LOCALIZED = []
ECO_TEXT = []
ECO_LAYERS = []
DARK_TEXT = {INK: "#DADADA", "#505050": "#A5A5A5", "#656562": "#A5A5A5", "#777773": "#929292",
             "#7D7D7C": "#A5A5A5", "#945039": "#BB9181", "#6F3827": "#BB9181", "#A44D2D": "#D79C82"}
# Per-card slots keep discovery independent of page-owned hardware availability.
# Values are ready, ready OLED, inactive, inactive OLED. Inactive normal
# backgrounds scale the approved RGB channels to 60%; their hue is retained.
HOME_COLORS = {
    "home_camera_bg": (WHITE, "#181818", "#929291", "#181818"),
    "home_camera_outline": ("#DADADA", "#DADADA", "#777777", "#777777"),
    "home_interact_bg": (ORANGE, "#291B16", "#993C22", "#181818"),
    "home_interact_shade": ("#291B16", "#291B16", "#181818", "#181818"),
    "home_interact_red": ("#D93630", "#D93630", "#858585", "#858585"),
    "home_interact_light": ("#FFF2D9", "#FFF2D9", "#E8E8E8", "#E8E8E8"),
    "home_interact_touch": ("#FFF1D8", "#FFF1D8", "#E8E8E8", "#E8E8E8"),
}
# Notice levels in notice_t order. Values are icon accent, toast fill, OLED
# toast fill and dialog panel; dark glyphs stay legible on every accent.
NOTICE_COLORS = {
    "info": ("#528CFF", "#E5E5E1", "#282828", SURFACE),
    "warning": ("#FFB020", "#E5E5E1", "#282828", SURFACE),
    "error": ("#FF5A4E", "#E5E5E1", "#282828", SURFACE),
}
NOTICE_GLYPH, NOTICE_INK = "i!×", "#161616"
DATA_CHARSETS = json.loads((UI / "locales/data-charsets.json").read_text())

# Numeric and closed-state labels do not need every file-preview character.
# Keeping their domains explicit preserves output while fitting retained UI flash.
TEXT_DOMAINS = {
    "home_version": "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-_+",
    "setting_brightness": "0123456789%", "setting_volume": "0123456789%",
    "setting_brightness_hint": "10–100%关闭低功耗后可调", "setting_volume_hint": "0–100%",
    "setting_eco_label": "开关", "setting_dfs": "DFS · 40–320 MHz未启用",
    "setting_auto_sleep_value": "关0123456789 s",
    "setting_saved": "已保存正在保存…保存失败，请重试",
    "sleep_time": "0123456789:",
    "sleep_mode": "准备休眠…USB 供电 · 暗屏电池供电 · Light sleep电源状态未确认休眠暂不可用",
    "sleep_detail": "准备中 · 点屏幕可返回USB 连接时仅降低亮度确认电池供电后才进入低功耗请唤醒后重试MCU 累计休眠 0123456789 秒",
    "key_ai_copy": "返回主页进入息屏唤醒屏幕请稍候已按下未按下",
    "key_boot_copy": "打开设置请稍候已按下未按下",
    "audio_tone_label": "播放提示音停止播放",
    "audio_record_label": "录音 3 秒停止录音",
    "audio_play_label": "回放录音停止播放",
    "home_imu_status": "--错误",
    "audio_level": "0123456789%",
    "audio_speaker_status": "听到声音即可听到提示音了吗？音频未就绪，请重试读写失败，请重试内存不足，请重试",
    "audio_status": "录音 3 秒，仅临时保留正在录音，请说话…录音完成，点回放试听正在回放录音…听到自己的声音了吗？听到提示音了吗？音频未就绪，请重试读写失败，请重试内存不足，请重试",
    "confirm_title": "确认烧写？摄像头插错接口低功耗模式已开启",
    "confirm_action": "确认烧写",
    "confirm_body": "摄像头模块按键灯传感器TOF 测距点阵LED热成像继电器IO 测试交互 · 左右侧接口\n将覆盖模块识别信息并校验。"
                    "摄像头仅支持左侧接口。\n请拔出后重新插入左侧接口。"
                    "低功耗下亮度锁定，最高 30%。\n关闭后会恢复之前设置的亮度。",
    "toast_glyph": NOTICE_GLYPH, "confirm_glyph": NOTICE_GLYPH, "idea_glyph": NOTICE_GLYPH,
    "confirm_cancel_copy": "取消",
    "confirm_idea_action": "保存重试",
    "storage_used": "0123456789. BKMGT-",
    "storage_free": "0123456789. BKMGT-",
    "eeprom_hint": "摄像头固定使用左侧接口交互模块固定使用右侧接口请按实际插入位置选择接口仅操作所选接口正在烧写，请勿拔出模块",
    "eeprom_profile_name": "摄像头模块按键灯传感器TOF 测距点阵LED热成像继电器IO 测试交互",
    "eeprom_status": "选择模块，确认后再烧写请先选择实际插入的接口正在烧写并校验…\n请勿拔出模块正在读取识别信息…烧写完成，校验通过读取成功操作失败，请检查对应接口",
    "file_row_meta": "0123456789. BKMGT-文件夹 · 点按查看",
    "key_l": "等待触摸未按下--",
    "key_r": "等待触摸未按下--",
    "key_l_title": "左侧触摸左侧按键", "key_r_title": "右侧触摸右侧按键",
    "key_l_down": "触摸中已按下", "key_r_down": "触摸中已按下",
    "key_l_hint": "轻触子板上的触摸片按下子板上的机械键", "key_r_hint": "轻触子板上的触摸片按下子板上的机械键",
    "pir": "暂无移动检测到移动--",
    "light": "0123456789%--",
    "button_ai": "已按下未按下",
    "button_boot": "已按下未按下",
    "button_ai_result": "等待测试请放开按键测试通过",
    "button_boot_result": "等待测试请放开按键测试通过",
    "ir_status": "发送红外已发送失败发送中…SENTFAIL",
    "camera_flash_label": "补光开",
    "camera_facing": "前置后置识别中",
    "camera_detection_status": "等待移动保持平稳请保持平稳检测不可用未发现色块%u 处目标0123456789",
    "camera_active_label": "移动红色绿色蓝色",
    "camera_tools_flash_label": "补光补光开",
    "camera_wait_title": "相机连接异常正在连接摄像头模块识别异常未检测到摄像头正在识别模块摄像头插错接口",
    "camera_loading_title": "正在连接摄像头正在识别模块",
    "interact_wait_title": "请将交互模块插在右侧交互模块已识别模块识别异常",
    "camera_waiting": "识别失败，请到「遇到问题」修复使用左侧接口，插入后自动识别正在自动重连…请稍候仅可用左侧接口，请插在左侧接口",
    "interact_waiting": "识别失败，请到「遇到问题」修复插入后自动识别正在连接交互模块…连接失败，请重新插入模块",
    "home_camera_state": "· 识别中已识别失败待接入插错接口",
    "home_interact_state": "· 识别中已识别失败待接入",
    "storage_status": "总容量 0123456789. BKMGT存储暂不可用，请稍后刷新正在读取存储信息",
    "nand_status": "0123456789 项暂时无法读取设备文件",
    "nand_path": DATA_CHARSETS["path"],
    "file_empty_message": "暂无文件暂时无法读取文件正在读取文件夹…",
    "interact_guide_copy": "先试一下灯光开关再操作子板上的触摸片或按键体验完成，继续探索正在连接交互模块…",
    "interact_guide_badge": "12…",
    "interact_guide_count": "12 /",
}
# Toasts are fixed product copy, not file/user data. Derive their complete
# vocabulary from the owning controller rather than every CJK literal in it.
controller_source = (ROOT / "components/app_factory/app_factory.c").read_text()
toast_copies = []
for call in re.findall(r"toast\(app,\s*(.*?)\);", controller_source, re.S):
    literals = [json.loads(value) for value in re.findall(r'"(?:\\.|[^"\\])*"', call)]
    if not literals:
        raise SystemExit("Declare the character domain for a dynamic toast")
    toast_copies.extend(literals)
TEXT_DOMAINS["toast_text"] = "".join(sorted(set(toast_copies)))
TEXT_DOMAINS["toast_text"] += "0123456789" + "".join(source + CATALOG[source] for source in (
    "已息屏 %lu 秒 · %s", "AI 键唤醒", "屏幕触摸唤醒", "屏幕已唤醒", "BOOT 键唤醒", "USB 接入唤醒"))

TEXT_DOMAINS.update({"led_state_" + str(i): "开关" for i in range(6)})
TEXT_DOMAINS.update({"led_state_" + str(i): "灯45 开关" for i in (4, 5)})


def translated_charset(characters):
    allowed = set(characters)
    return characters + "".join(english for source, english in CATALOG.items()
                                 if set(source) <= allowed)


TEXT_DOMAINS.update({
    "idea_body": "将当前 IDEA 保存到 NAND Flash？检查当前版本…正在保存…正在校验…正在提交…已保存到 NAND Flash。\n在 Vibe Mode 的「我的 IDEA」中打开。IDEA 已保存，状态标记失败。\n请重试。存储空间不足，请释放空间后重试。存储读写失败，请稍后重试。",
    "idea_percent": "0123456789%", "idea_cancel_copy": "取消完成", "idea_save_copy": "保存重试",
    "vibe_enter_copy": "进入 Vibe Mode正在…",
})

for key, copy in {
    "confirm_title": "格式化 NAND Flash？",
    "confirm_body": "将清空 NAND Flash 的全部文件，\n再自动保存当前 IDEA。",
    "confirm_action": "格式化并保存",
}.items():
    TEXT_DOMAINS[key] = TEXT_DOMAINS.get(key, "") + copy

for key, domain in TEXT_DOMAINS.items():
    TEXT_DOMAINS[key] = translated_charset(domain)
# Keep the save dialog vocabulary exact instead of admitting unrelated copy
# whose Chinese characters happen to be a subset of the status messages.
idea_copies = ("将当前 IDEA 保存到 NAND Flash？", "检查当前版本…", "正在保存…", "正在校验…", "正在提交…", "正在格式化…",
    "已保存到 NAND Flash。\n在 Vibe Mode 的「我的 IDEA」中打开。", "IDEA 已保存，状态标记失败。\n请重试。",
    "存储空间不足，请释放空间后重试。", "存储读写失败，请稍后重试。")
TEXT_DOMAINS["idea_body"] = "".join(copy + CATALOG[copy] for copy in idea_copies)
TEXT_DOMAINS["confirm_body"] += CATALOG["%s · %s\n将覆盖模块识别信息并校验。"]
TEXT_DOMAINS["nand_status"] += " items"
TEXT_DOMAINS["storage_status"] += CATALOG["总容量 %s"]
TEXT_DOMAINS["file_row_meta"] += "File · "
TEXT_DOMAINS["sleep_detail"] += CATALOG["MCU 累计休眠 %lu 秒"] + "0123456789"
for led in range(6):
    TEXT_DOMAINS["led_state_" + str(led)] += "L ONF"


def inside_template(parent):
    while parent >= 0:
        obj = OBJECTS[parent]
        if obj.get("template"):
            return True
        parent = obj["parent"]
    return False


def check_text_domains():
    source = (ROOT / "components/app_factory/app_factory.c").read_text()
    for match in re.finditer(r"text\(app,\s*GSP_FACTORY_BIND_(\w+),(.+?)\);", source, re.S):
        bind = match[1].lower()
        if bind not in TEXT_DOMAINS:
            continue
        literals = re.findall(r'"(?:\\.|[^"\\])*"', match[2])
        actual = "".join(json.loads(value) for value in literals)
        missing = set(actual) - set(TEXT_DOMAINS[bind])
        if missing:
            raise SystemExit(f"Dynamic text domain {bind} misses: {''.join(sorted(missing))}")
    block = source.split("static void render_eeprom", 1)[1].split("static void sync_eeprom_view", 1)[0]
    for assignment in re.findall(r"message\s*=\s*([^;]+);", block):
        actual = "".join(json.loads(value) for value in re.findall(r'"(?:\\.|[^"\\])*"', assignment))
        missing = set(actual) - set(TEXT_DOMAINS["eeprom_status"])
        if missing:
            raise SystemExit(f"EEPROM result domain misses: {''.join(sorted(missing))}")


def add(kind, parent, x, y, w, h, **attrs):
    obj = dict(type=kind, parent=parent, x=x, y=y, w=w, h=h)
    obj.update(attrs)
    OBJECTS.append(obj)
    return len(OBJECTS) - 1


def dynamic(value, low, high):
    return dict(default=value, min=low, max=high)


def box(parent, x, y, w, h, color=SURFACE, radius=18, **attrs):
    return add("container", parent, x, y, w, h, bg_color=color, radius=radius, **attrs)


def label(parent, x, y, w, h, text, size=18, color=TEXT, bold=False, align="left", bind=None, font=None, **attrs):
    # Adjacent text sizes share a baked pack; retain the larger, clearer size.
    size = {15: 16, 17: 18, 19: 20}.get(size, size)
    has_copy = re.search(r"[\u3400-\u9fff]", text) and text not in UNTRANSLATED
    if has_copy and text not in CATALOG:
        raise SystemExit(f"Missing English UI copy: {text}")
    if has_copy and not inside_template(parent):
        if not bind:
            bind = "copy_" + str(len(LOCALIZED)).zfill(3)
        LOCALIZED.append((bind, text))
        attrs["font_charset"] = TEXT_DOMAINS.get(bind, "") + text + CATALOG[text]
    if bind:
        attrs.update(bind=bind)
        if "font_charset" not in attrs:
            if bind not in TEXT_DOMAINS:
                raise SystemExit(f"Declare a character domain for dynamic text: {bind}")
            attrs["font_charset"] = TEXT_DOMAINS[bind]
    elif "font_charset" in attrs:
        attrs["font_charset"] = translated_charset(attrs["font_charset"])
    elif not has_copy:
        attrs["font_charset"] = text
    index = add("label", parent, x=x, y=y, w=w, h=h, text=text, font=font or (BOLD if bold else FONT),
                font_size=size, fg_color=color, text_align=align, **attrs)
    if color in DARK_TEXT and not inside_template(parent):
        # GSP 1.5.1 exposes theme fills. Alternate glyph layers preserve both
        # dynamic localized text and readable foregrounds on dark OLED cards.
        layer_bind = "oled_text_" + str(len(ECO_LAYERS))
        layer = visible_layer(parent, x, y, w, h, layer_bind, True)
        ECO_LAYERS.append(layer_bind)
        extra = dict(attrs)
        if bind:
            extra["bind"] = bind + "_oled"
            ECO_TEXT.append((bind, extra["bind"]))
        add("label", layer, 0, 0, w, h, text=text, font=font or (BOLD if bold else FONT),
            font_size=size, fg_color=DARK_TEXT[color], text_align=align, **extra)
    return index


def image(parent, x, y, w, h, file, callback=None, **attrs):
    if callback:
        attrs["callback"] = callback
    attrs.setdefault("codec", "lossless")
    return add("image", parent, x, y, w, h, image=ASSETS + file + ".png", **attrs)


def button(parent, x, y, w, h, text, callback, color=SURFACE, ink=TEXT, size=21, **attrs):
    attrs.setdefault("radius", 18)
    index = add("button", parent, x, y, w, h, bg_color="#00000000", callback=callback, **attrs)
    box(index, 0, 0, w, h, color, attrs["radius"])
    if text:
        label(index, 8, 0, w - 16, h, text, size, ink, align="center", callback=callback)
    return index


def page(name, title=None, *, title_width=184, help_button=True):
    index = add("layer", -1, dynamic(0, -8, 8), dynamic(0, 0, 16), 480, 480,
                name=name, bind=name, bind_target="visible", hidden=name != "home")
    if title:
        control = add("button", index, 4, 4, 72, 72, bg_color="#00000000", callback="back")
        box(control, 8, 8, 56, 56, SURFACE, 28)
        image(control, 24, 24, 24, 24, "back", "back")
        label(index, 84, 20, title_width, 40, title, 24, bold=True)
        if help_button and name not in ("help_page", "community_page", "settings_page"):
            control = button(index, 408, 12, 56, 56, "", "detail_help", BG, radius=28)
            image(control, 16, 16, 25, 25, "question_detail", "detail_help")
    return index


def visible_layer(parent, x, y, w, h, bind, hidden=False, **attrs):
    return add("layer", parent, x, y, w, h, bind=bind, bind_target="visible", hidden=hidden, **attrs)


def notice_icon(parent, x, y, size, bind, font_size, theme):
    """Level circle; the controller sets its accent slot and glyph together."""
    box(parent, x, y, size, size, {"theme": theme}, size // 2)
    label(parent, x, y, size, size, "i", font_size, NOTICE_INK, True, "center", bind=bind)


def home():
    root = page("home")
    label(root, 24, 19, 148, 26, "--", 18, bind="home_version")
    box(root, 316, 30, 4, 4, "#D93630", 2, name="auto_dot", opacity=dynamic(180, 0, 255))
    label(root, 328, 20, 136, 26, "插入后自动识别", 17, DIM)
    badge = visible_layer(root, 328, 44, 136, 18, "home_idea_saved", True)
    label(badge, 0, 0, 136, 18, "NAND 已保存", 13, DIM)
    imu = button(root, 176, 8, 96, 48, "", "imu_center", BG, radius=0)
    label(imu, 0, 3, 44, 20, "IMU", 13, DIM, callback="imu_center")
    label(imu, 0, 23, 44, 20, "归中", 13, DIM, callback="imu_center")
    level = box(imu, 48, 0, 48, 48, "#1D1D1D", 24, border_color="#454545", border_width=1, callback="imu_center")
    ready = visible_layer(level, 0, 0, 48, 48, "home_imu_ready", True)
    box(ready, 23, 11, 1, 26, "#555555", 0, callback="imu_center")
    box(ready, 11, 23, 26, 1, "#555555", 0, callback="imu_center")
    box(ready, dynamic(19, 2, 36), dynamic(19, 2, 36), 10, 10, ORANGE, 5, name="home_imu_ball", callback="imu_center")
    absent = visible_layer(level, 0, 0, 48, 48, "home_imu_unavailable")
    label(absent, 2, 0, 44, 48, "--", 13, DIM, bind="home_imu_status", align="center", callback="imu_center")
    for name, x, color, title, callback in [
        ("home_camera", 16, WHITE, "相机预览", "home_camera"),
        ("home_interact", 246, ORANGE, "多功能体验", "home_interact"),
    ]:
        color = {"theme": name + "_bg"}
        card = button(root, dynamic(x, x - 2, x + 2), dynamic(64, 64, 80), 218, 272, "", callback,
                      color, INK, name=name, radius=24)
        label(card, 9, 20, 200, 38, title, 28, INK, True, "center", callback=callback)
        label(card, 21, 62, 176, 24, "· 待接入", 17, "#7D7D7C" if x == 16 else "#945039",
              align="center", bind="home_camera_state" if x == 16 else "home_interact_state", callback=callback)
        if x == 16:
            image(card, 13, 84, 192, 156, "camera_body", callback, bind="camera_art", bind_target="visible")
            image(card, 13, 84, 192, 156, "camera_body_inactive", callback,
                  bind="camera_inactive_art", bind_target="visible", hidden=True)
            eco_art = visible_layer(card, 13, 84, 192, 156, "camera_eco_art", True)
            box(eco_art, 18, 40, 156, 100, {"theme": "home_camera_outline"}, 22, callback=callback)
            box(eco_art, 60, 20, 72, 36, {"theme": "home_camera_outline"}, 14, callback=callback)
            box(eco_art, 24, 46, 144, 88, "#181818", 16, callback=callback)
            box(eco_art, 66, 26, 60, 36, "#181818", 10, callback=callback)
            box(eco_art, 66, 40, 60, 30, "#181818", 0, callback=callback)
            image(card, 76, 135, 66, 66, "focus_canvas", callback,
                  codec="lossless", bind="home_focus", name="home_focus")
            image(card, 18, 234, 20, 20, "arrow_left_camera", callback, bind="camera_arrow", bind_target="visible")
            arrow = visible_layer(card, dynamic(18, 10, 18), 230, 24, 28, "camera_eco_arrow", True,
                                  name="home_camera_insert_arrow")
            label(arrow, 0, 0, 24, 28, "←", 21, "#505050", callback=callback)
            label(card, 43, 232, 106, 24, "插在左侧", 17, "#505050", callback=callback)
        else:
            image(card, 45, 98, 128, 128, "module_board", callback, bind="module_ready_art", bind_target="visible")
            image(card, 45, 98, 128, 128, "module_board_inactive", callback,
                  bind="module_inactive_art", bind_target="visible", hidden=True)
            box(card, 45, 98, 128, 128, {"theme": "home_interact_shade"}, 0, name="module_art", opacity=dynamic(0, 0, 255))
            manifest = json.loads((UI / ASSETS / "manifest.json").read_text())
            for i, rect in enumerate(manifest["geometry"]["leds"]):
                box(card, round(rect["x"] - 240 + 1) - 3, round(rect["y"] - 64 + 1), 5, 5,
                    {"theme": "home_interact_red" if i == 0 else "home_interact_light"}, 2,
                    name=f"home_led_{i}", opacity=dynamic(0, 0, 255), callback=callback)
            touch = manifest["geometry"]["touchPads"][0]
            tx, ty, tw, th = round(touch["x"] - 240) - 3, round(touch["y"] - 64), round(touch["w"]), round(touch["h"])
            for i, (xx, yy, ww, hh) in enumerate([(tx, ty, tw, 3), (tx, ty + th - 3, tw, 3), (tx, ty, 3, th), (tx + tw - 3, ty, 3, th)]):
                box(card, xx, yy, ww, hh, {"theme": "home_interact_touch"}, 1, name=f"home_touch_{i}", opacity=dynamic(0, 0, 255))
            box(card, 156, 204, 4, 4, {"theme": "home_interact_red"}, 2, name="home_ir", opacity=dynamic(0, 0, 255))
            label(card, 97, 232, 104, 24, "插在右侧", 17, "#6F3827", callback=callback)
            image(card, 186, 234, 20, 20, "arrow_right_module", callback, bind="module_arrow", bind_target="visible")
            arrow = visible_layer(card, dynamic(184, 184, 192), 230, 24, 28, "module_eco_arrow", True,
                                  name="home_interact_insert_arrow")
            label(arrow, 0, 0, 24, 28, "→", 21, "#505050", callback=callback)
        box(card, 0, 0, 218, 272, "#000000", 24, name=name + "_cover", opacity=dynamic(0, 0, 255))
        box(card, 0, 0, 218, 272, "#000000", 24, name=name + "_press", opacity=dynamic(0, 0, 36))
    box(root, 239, 88, 2, 224, "#4A3B32", 1, name="home_card_divider")
    support = box(root, dynamic(16, 14, 18), dynamic(350, 350, 366), 448, 112, "#1B1B1B", 19,
                  border_color="#2D2D2D", border_width=1, name="home_support")
    for i, (text, hint, glyph, callback) in enumerate([
        ("遇到问题", "文件与设备排查", "help", "home_help"),
        ("加入社群", "扫码交流", "community", "home_community"),
    ]):
        row = button(support, 1, 1 + 55 * i, 446, 55, "", callback, "#1B1B1B", radius=0, opacity=0)
        image(row, 18, 15, 24, 24, glyph, callback)
        label(row, 55, 0, 138, 55, text, 21, callback=callback)
        label(row, 212, 0, 186, 55, hint, 17, "#9D9D9D", align="right", callback=callback)
        image(row, 416, 19, 16, 16, "chevron", callback)
    box(support, 1, 55, 446, 1, "#303030", 0)
    box(support, 0, 0, 448, 112, "#000000", 0, name="home_support_cover", opacity=dynamic(0, 0, 255))


def missing(parent, kind):
    waiting = visible_layer(parent, 0, 88, 480, 376, kind + "_missing")
    box(waiting, 24, 0, 432, 348, "#171717", 24, border_color="#292929", border_width=1)
    box(waiting, 210, 65, 60, 60, BG, 30, border_color="#505050", border_width=2)
    image(waiting, 228, 83, 24, 24, "camera_wait" if kind == "camera" else "module_wait")
    box(waiting, dynamic(236, 204, 268), dynamic(65, 59, 123), 8, 8, "#D93630", 4, name=kind + "_spinner")
    if kind == "camera":
        # Covers the icon and the spinner orbit with the error mark.
        badge = visible_layer(waiting, 206, 61, 68, 68, "camera_wrong_port", True)
        box(badge, 0, 0, 68, 68, "#171717", 34)
        box(badge, 8, 8, 52, 52, NOTICE_COLORS["error"][0], 26)
        label(badge, 8, 8, 52, 52, "×", 28, NOTICE_INK, True, "center")
    label(waiting, 24, 155, 432, 40, "请将摄像头插在左侧" if kind == "camera" else "请将交互模块插在右侧",
          24, bold=True, align="center", bind=kind + "_wait_title")
    label(waiting, 36, 211, 408, 28, "插入后自动识别", 18, DIM, align="center", bind=kind + "_waiting")
    label(waiting, 40, 290, 400, 26, "连接帮助在右上角", 17, DIM, align="center")


def experience():
    root = page("camera_page")
    back = add("button", root, 4, 4, 72, 72, bg_color="#00000000", callback="back")
    box(back, 8, 8, 56, 56, BG, 16)
    add("image", back, 24, 24, 24, 24, image="assets/icons/camera-back.png", codec="lossless")
    label(root, 84, 16, 100, 44, "相机", 24, bold=True)
    label(root, 188, 16, 84, 44, "识别中", 18, DIM, align="center", bind="camera_facing")
    flash = button(root, 288, 16, 120, 44, "", "camera_flash", SURFACE, radius=12)
    box(flash, 0, 0, 120, 44, "#30241E", 12, border_color=ORANGE, border_width=1,
        bind="camera_flash_active", bind_target="visible", hidden=True)
    add("image", flash, 12, 10, 24, 24, image="assets/icons/camera-light.png", codec="lossless")
    label(flash, 44, 0, 72, 44, "补光", 18, WHITE, bind="camera_flash_label")
    more = button(root, 420, 16, 44, 44, "", "camera_tools_open", BG, radius=12)
    for x in (12, 20, 28): box(more, x, 20, 4, 4, WHITE, 2)
    content = visible_layer(root, 0, 0, 480, 480, "camera_content", True)
    image(content, 16, 76, 448, 320, "preview_canvas", codec="lossless", bind="camera_canvas", name="camera_canvas")
    for suffix, x, y in [("tl", 16, 76), ("tr", 440, 76), ("bl", 16, 372), ("br", 440, 372)]:
        image(content, x, y, 24, 24, "camera_corner_" + suffix)
    status = visible_layer(content, 28, 88, 124, 32, "camera_detection_chip", True)
    box(status, 0, 0, 124, 32, "#171717", 8, opacity=220)
    label(status, 8, 0, 108, 32, "等待移动", 18, WHITE, bind="camera_detection_status")
    exit_chip = visible_layer(content, 332, 82, 120, 44, "camera_detection_exit", True)
    add("button", exit_chip, 0, 0, 120, 44, bg_color="#00000000", radius=8, callback="camera_detection_exit")
    box(exit_chip, 0, 6, 120, 32, "#171717", 8, opacity=220)
    for color, ink in [("motion", ORANGE), ("red", "#FF5A4E"), ("green", "#59D996"), ("blue", "#528CFF")]:
        box(exit_chip, 12, 18, 8, 8, ink, 4, bind="camera_exit_" + color, bind_target="visible", hidden=True)
    label(exit_chip, 28, 6, 64, 32, "蓝色", 18, WHITE, bind="camera_active_label")
    label(exit_chip, 96, 6, 24, 32, "×", 21, DIM, align="center")
    box(content, 16, 408, 448, 56, "#191919", 16)
    for i, (tool, title, ink) in enumerate([("motion", "移动", WHITE), ("red", "红", "#FF5A4E"), ("green", "绿", "#59D996"), ("blue", "蓝", "#528CFF")]):
        action = "camera_mode_motion" if i == 0 else "camera_color_" + tool
        target = button(content, 16 + 112 * i, 408, 112, 56, "", action, "#00000000", radius=14)
        active = visible_layer(target, 0, 0, 112, 56, "camera_tool_" + tool + "_active", True)
        box(active, 4, 4, 104, 48, "#303030", 12)
        box(active, 44, 49, 24, 3, ORANGE, 1)
        if i == 0:
            label(target, dynamic(22, 0, 60), 16, 24, 24, "↔", 24, WHITE, align="center", name="camera_picker_icon_" + tool)
        else:
            box(target, dynamic(38, 0, 60), 23, 10, 10, ink, 5, name="camera_picker_icon_" + tool)
        label(target, dynamic(54 if i == 0 else 56, 0, 64), 14, 64, 28, title, 18, WHITE, name="camera_picker_label_" + tool)
    loading = visible_layer(content, 16, 76, 448, 320, "camera_loading", True)
    box(loading, 0, 0, 448, 320, "#171717", 0)
    label(loading, 24, 116, 400, 40, "正在连接摄像头", 24, bold=True,
          align="center", bind="camera_loading_title")
    label(loading, 24, 166, 400, 28, "请稍候", 18, DIM, align="center")
    missing(root, "camera")
    tools = visible_layer(root, 0, 0, 480, 480, "camera_tools", True)
    box(tools, 0, 0, 480, 480, "#000000", 0, callback="camera_tools_dismiss", opacity=150)
    panel = box(tools, 0, dynamic(256, 256, 480), 480, 224, "#20201F", 24, name="camera_tools_panel", callback="camera_tools_ignore")
    box(panel, 218, 10, 44, 5, "#707070", 2, callback="camera_tools_ignore")
    label(panel, 24, 23, 280, 32, "相机工具", 24, WHITE, True)
    button(panel, 408, 12, 48, 48, "×", "camera_tools_close", "#00000000", WHITE, 26)
    for i, (name, title, glyph) in enumerate([
            ("camera_tools_flash", "补光", "sun"), ("camera_flip", "翻转画面", "flip"),
            ("camera_capture", "检查画面", "camera_wait"), ("detail_help", "遇到问题", "question_detail")]):
        item = button(panel, 12 + 228 * (i % 2), 76 + 68 * (i // 2), 228, 60, "", name, "#00000000", radius=12)
        if i == 0:
            box(item, 6, 0, 216, 60, "#30241E", 12, bind="camera_tools_flash_active", bind_target="visible", hidden=True, callback=name)
        if glyph == "sun":
            add("image", item, 18, 18, 24, 24, image="assets/icons/camera-light.png", codec="lossless")
        else:
            image(item, 18, 18, 25 if glyph == "question_detail" else 24, 25 if glyph == "question_detail" else 24, glyph)
        label(item, 56, 16, 164, 28, title, 18, WHITE, bind="camera_tools_flash_label" if i == 0 else None)
    box(panel, 240, 76, 1, 128, "#383838", 0, callback="camera_tools_ignore")
    box(panel, 24, 144, 432, 1, "#383838", 0, callback="camera_tools_ignore")

    root = page("interact_page", "多功能体验")
    content = visible_layer(root, 0, 0, 480, 480, "interact_content", True)
    box(content, 296, 36, 5, 5, ORANGE, 3)
    label(content, 308, 26, 96, 26, "右侧已连接", 15, DIM)
    guide = box(content, 16, 76, 448, 32, WHITE, 10)
    box(guide, 9, 7, 18, 18, ORANGE, 9)
    label(guide, 9, 4, 18, 24, "1", 13, INK, align="center", bind="interact_guide_badge")
    complete = visible_layer(guide, 0, 0, 448, 32, "interact_guide_complete", True)
    box(complete, 0, 0, 448, 32, ORANGE, 10)
    box(complete, 9, 7, 18, 18, INK, 9)
    label(complete, 9, 4, 18, 24, "2", 13, WHITE, align="center")
    label(guide, 37, 3, 340, 26, "先试一下灯光开关", 16, INK, bind="interact_guide_copy")
    label(guide, 386, 4, 48, 24, "1 / 2", 14, INK, align="right", bind="interact_guide_count")
    for i in range(4):
        control = button(content, 16 + i * 114, 120, 106, 44, "", f"led_{i}", radius=12)
        box(control, 10, 18, 8, 8, "#535353", 4, border_color="#8A8A8A", border_width=1, callback=f"led_{i}")
        active = visible_layer(control, 0, 0, 106, 44, f"led_{i}", True)
        box(active, 0, 0, 106, 44, "#30251E", 12, border_color=ORANGE, border_width=1, callback=f"led_{i}")
        box(active, 9, 17, 10, 10, ORANGE, 5, callback=f"led_{i}")
        label(control, 25, 10, 54, 24, "LED " + str(i), 16, callback=f"led_{i}")
        label(control, 75, 11, 26, 24, "关", 14, DIM, bind=f"led_state_{i}", callback=f"led_{i}")
    for x, side, led in [(16, "left", 5), (246, "right", 4)]:
        pane = box(content, x, 176, 218, 184, WHITE, 22)
        touch = visible_layer(pane, 35, 72, 148, 68, "touch_icon_" + side)
        image(touch, 0, 0, 148, 68, "touch_pad_idle")
        box(touch, 0, 0, 148, 68, WHITE, 0, name="touch_art_" + side, opacity=dynamic(0, 0, 255))
        idle = visible_layer(pane, 0, 0, 218, 184, "key_l_idle" if side == "left" else "key_r_idle")
        box(idle, 14, 165, 6, 6, "#999995", 3)
        label(idle, 28, 154, 96, 26, "等待触摸", 16, "#656562", bind="key_l" if side == "left" else "key_r")
        state = visible_layer(pane, 0, 0, 218, 184, "key_l_active" if side == "left" else "key_r_active", True)
        box(state, 0, 0, 218, 184, WHITE, 22, border_color=ORANGE, border_width=2)
        touch = visible_layer(state, 35, 72, 148, 68, "touch_active_icon_" + side)
        image(touch, 0, 0, 148, 68, "touch_pad_active")
        box(touch, 0, 0, 148, 68, WHITE, 0, name="touch_active_art_" + side, opacity=dynamic(0, 0, 255))
        for owner, active in [(idle, False), (state, True)]:
            # A raised keycap, switch housing and two contacts distinguish a
            # mechanical key from the finger/pad illustration. No raster copy.
            key = visible_layer(owner, 35, 72, 148, 68,
                                ("key_active_icon_" if active else "key_icon_") + side, True)
            ink = ORANGE if active else "#292929"
            box(key, 51, 51, 5, 12, ink, 1)
            box(key, 92, 51, 5, 12, ink, 1)
            box(key, 40, 30, 68, 26, "#FAE5DA" if active else "#DDDDD7", 5, border_color=ink, border_width=2)
            box(key, 66, 22, 16, 14, ink, 2)
            box(key, 45, 3 if not active else 9, 58, 30, ink, 7)
            box(key, 51, 7 if not active else 13, 46, 18, WHITE, 4)
        box(state, 35, 72, 148, 68, WHITE, 0, name="touch_" + side + "_feedback", opacity=dynamic(0, 0, 85))
        box(state, 14, 165, 6, 6, ORANGE, 3)
        label(state, 28, 154, 96, 26, "触摸中", 16, "#A44D2D", bind="key_l_down" if side == "left" else "key_r_down")
        label(pane, 14, 14, 112, 30, "左侧触摸" if side == "left" else "右侧触摸", 18, INK, True,
              bind="key_l_title" if side == "left" else "key_r_title")
        control = button(pane, 124, 10, 80, 44, "", f"led_{led}", "#E5E5E1", INK, radius=11)
        box(control, 12, 18, 8, 8, "#AEAEA8", 4, border_color="#8A8A83", border_width=1, callback=f"led_{led}")
        active = visible_layer(control, 0, 0, 80, 44, f"led_{led}", True)
        box(active, 0, 0, 80, 44, "#FAE5DA", 11, border_color=ORANGE, border_width=1, callback=f"led_{led}")
        box(active, 11, 17, 10, 10, ORANGE, 5, callback=f"led_{led}")
        label(control, 26, 10, 48, 24, "灯" + str(led) + " 关", 14, INK, bind=f"led_state_{led}", callback=f"led_{led}")
        label(pane, 14, 46, 190, 24, "轻触子板上的触摸片", 16, "#656562", align="center", bind="key_l_hint" if side == "left" else "key_r_hint")
    action = button(content, 16, 374, 104, 90, "", "ir_send", ORANGE, INK, radius=18)
    image(action, 40, 15, 24, 24, "infrared", "ir_send")
    label(action, 8, 53, 88, 26, "发送红外", 17, INK, bind="ir_status", align="center", callback="ir_send")
    pir = box(content, 132, 374, 196, 90, radius=18)
    image(pir, 14, 18, 24, 24, "motion_gray")
    idle = visible_layer(pir, 0, 0, 196, 90, "pir_idle")
    label(idle, 49, 45, 134, 26, "暂无移动", 16, bind="pir")
    active = visible_layer(pir, 0, 0, 196, 90, "pir_active", True)
    box(active, 0, 0, 196, 90, SURFACE, 18, border_color=ORANGE, border_width=1)
    image(active, 14, 18, 24, 24, "motion_active")
    label(active, 49, 45, 134, 26, "检测到移动", 16)
    label(pir, 49, 11, 134, 24, "人体感应", 16, DIM)
    light = box(content, 340, 374, 124, 90, radius=18)
    label(light, 12, 9, 82, 24, "环境光", 15, DIM)
    image(light, 94, 13, 16, 16, "sun_small")
    label(light, 12, 33, 100, 38, "--%", 26, "#FFAD8F", bind="light")
    box(light, 12, 77, 100, 3, "#494949", 2)
    box(light, 12, 77, dynamic(1, 1, 100), 3, "#FF8F6C", 2, name="interact_light_progress")
    missing(root, "interact")


def faq():
    root = page("help_page", "遇到问题")
    control = button(root, 344, 12, 56, 56, "", "setting_language", BG, radius=28)
    add("image", control, 9, 9, 38, 38, image="assets/icons/settings-language-38-cream.png", codec="lossless", callback="setting_language")
    control = button(root, 408, 12, 56, 56, "", "help_settings", BG, radius=28)
    add("image", control, 8, 8, 40, 40, image="assets/icons/home-settings-40.png", codec="lossless", callback="help_settings")
    label(root, 24, 84, 432, 28, "从这里开始排查", 17, DIM)
    data = [
        ("module", "模块无法识别？", "检查接口与识别信息", "H"),
        ("keys", "按键无响应？", "查看按键与接口电平", "B"),
        ("audio", "麦克风或喇叭没声音？", "播放提示音、录音和回放", "J"),
        ("storage", "查看存储空间？", "查看容量与文件信息", None),
        ("vibe", "切换 IDEA", "返回 Vibe Mode 选择", None),
    ]
    for i, (name, title, description, glyph) in enumerate(data):
        paper = i == 0
        color = INK if paper else TEXT
        control = button(root, 24, 116 + i * 70, 432, 62, "", "faq_" + name + "_open", WHITE if paper else SURFACE, radius=20)
        if name == "vibe":
            add("image", control, 17, 15, 32, 32, image="assets/icons/idea-switch.png", codec="lossless")
        elif glyph:
            label(control, 16, 14, 34, 34, glyph, 32, color, align="center", font="fonts/MosaicoModules.ttf", font_charset=glyph)
            label(control, 16, 14, 34, 34, glyph.lower(), 32, "#D93630", align="center", font="fonts/MosaicoModules.ttf", font_charset=glyph.lower())
        else:
            image(control, 21, 19, 24, 24, "folder")
            box(control, 37, 34, 4, 4, "#D93630", 2)
        label(control, 66, 5, 328, 27, title, 22, color, True)
        label(control, 66, 34, 334, 22, description, 17, "#656562" if paper else DIM)
        image(control, 400, 22, 20 if paper else 16, 20 if paper else 16, "arrow_next" if paper else "chevron_surface")

    vibe = page("vibe_page", "切换 IDEA", help_button=False)
    box(vibe, 24, 104, 432, 252, SURFACE, 24)
    add("image", vibe, 224, 148, 32, 32, image="assets/icons/idea-switch.png", codec="lossless")
    label(vibe, 44, 212, 392, 38, "Vibe Mode", 24, TEXT, True, align="center")
    label(vibe, 48, 262, 384, 28, "关机后，长按开机键 1 秒，", 20, DIM, align="center")
    label(vibe, 48, 298, 384, 28, "进入 Vibe Mode 切换 IDEA。", 20, DIM, align="center")
    control = button(vibe, 24, 388, 432, 64, "", "vibe_enter", ORANGE, INK, radius=20)
    label(control, 12, 0, 408, 64, "进入 Vibe Mode", 22, INK, True, align="center", bind="vibe_enter_copy", callback="vibe_enter")

    root = page("audio_page", "音频测试")
    label(root, 24, 84, 432, 28, "先听提示音，再说句话", 17, DIM)
    speaker = box(root, 24, 126, 432, 116, WHITE, 24)
    label(speaker, 16, 20, 34, 34, "K", 32, INK, align="center", font="fonts/MosaicoModules.ttf", font_charset="K")
    label(speaker, 16, 20, 34, 34, "k", 32, "#D93630", align="center", font="fonts/MosaicoModules.ttf", font_charset="k")
    label(speaker, 68, 14, 190, 32, "喇叭", 22, INK, True)
    label(speaker, 18, 77, 396, 25, "听到声音即可", 17, "#656562", bind="audio_speaker_status")
    action = button(speaker, 270, 20, 144, 48, "", "audio_tone", INK, WHITE, radius=14)
    label(action, 6, 0, 132, 48, "播放提示音", 18, WHITE, bind="audio_tone_label", align="center")
    disabled = visible_layer(speaker, 270, 20, 144, 48, "audio_tone_disabled", True)
    box(disabled, 0, 0, 144, 48, WHITE, 14, opacity=160)
    microphone = box(root, 24, 254, 432, 202, SURFACE, 24)
    label(microphone, 16, 18, 34, 34, "J", 32, TEXT, align="center", font="fonts/MosaicoModules.ttf", font_charset="J")
    label(microphone, 16, 18, 34, 34, "j", 32, "#D93630", align="center", font="fonts/MosaicoModules.ttf", font_charset="j")
    label(microphone, 68, 12, 270, 32, "麦克风", 22, TEXT, True)
    label(microphone, 352, 18, 62, 26, "0%", 17, DIM, bind="audio_level", align="right")
    label(microphone, 18, 64, 396, 30, "录音 3 秒，仅临时保留", 17, DIM, bind="audio_status")
    box(microphone, 18, 106, 396, 8, "#424242", 4)
    box(microphone, 18, 106, dynamic(1, 1, 396), 8, ORANGE, 4, name="audio_level_bar")
    record = button(microphone, 18, 136, 192, 48, "", "audio_record", WHITE, INK, radius=14)
    label(record, 6, 0, 180, 48, "录音 3 秒", 18, INK, bind="audio_record_label", align="center")
    disabled = visible_layer(microphone, 18, 136, 192, 48, "audio_record_disabled", True)
    box(disabled, 0, 0, 192, 48, SURFACE, 14, opacity=160)
    playback = button(microphone, 222, 136, 192, 48, "", "audio_play", "#363636", TEXT, radius=14)
    label(playback, 6, 0, 180, 48, "回放录音", 18, TEXT, bind="audio_play_label", align="center")
    disabled = visible_layer(microphone, 222, 136, 192, 48, "audio_play_disabled")
    box(disabled, 0, 0, 192, 48, SURFACE, 14, opacity=160)
    root = page("community_page", "加入社群")
    label(root, 24, 84, 432, 28, "交流玩法，分享你的作品", 20, DIM, align="center")
    zh_qr = visible_layer(root, 82, 128, 316, 316, "community_qr_zh")
    image(zh_qr, 0, 0, 316, 316, "community_qr")
    en_qr = visible_layer(root, 82, 128, 316, 316, "community_qr_en", True)
    add("image", en_qr, 0, 0, 316, 316, image="assets/community-qr-en-original.png", codec="lossless")
    for suffix, x, y in [("tl", 0, 0), ("tr", 292, 0), ("bl", 0, 292), ("br", 292, 292)]:
        image(en_qr, x, y, 24, 24, "camera_corner_" + suffix)


def diagnostics():
    root = page("eeprom_page", "模块识别修复")
    label(root, 24, 84, 432, 28, "选择模块，再核对插入的接口", 19, DIM)
    chooser = button(root, 24, 126, 432, 70, "", "eeprom_profile_open", radius=20)
    label(chooser, 18, 8, 350, 30, "摄像头模块", 22, bold=True, bind="eeprom_profile_name", callback="eeprom_profile_open")
    label(chooser, 18, 40, 350, 24, "全部 9 种原有模块模板", 16, DIM, callback="eeprom_profile_open")
    image(chooser, 394, 25, 18, 18, "chevron_surface", "eeprom_profile_open")
    box(chooser, 0, 0, 432, 70, BG, 20, opacity=145, bind="eeprom_chooser_disabled", bind_target="visible", hidden=True)
    label(root, 24, 211, 432, 26, "模块实际插在哪一侧？", 18, DIM)
    for i, side in enumerate(("left", "right")):
        control = button(root, 24 + i * 222, 246, 210, 52, "", "eeprom_slot_" + side, radius=16)
        box(control, 0, 0, 210, 52, SURFACE, 16, border_color=ORANGE, border_width=2,
            bind="eeprom_" + side + "_selected", bind_target="visible", hidden=i != 0, callback="eeprom_slot_" + side)
        label(control, 8, 0, 194, 52, "← 左侧接口" if i == 0 else "右侧接口 →", 20, align="center", callback="eeprom_slot_" + side)
        box(control, 0, 0, 210, 52, BG, 16, opacity=150, bind="eeprom_" + side + "_disabled", bind_target="visible", hidden=i == 0)
    box(root, 24, 316, 432, 46, "#171717", 16, border_color="#303030", border_width=1)
    box(root, 40, 330, 3, 18, ORANGE, 2)
    label(root, 56, 324, 384, 30, "选择模块，确认后再烧写", 19, bind="eeprom_status")
    label(root, 24, 373, 432, 24, "摄像头固定使用左侧接口", 17, DIM, align="center", bind="eeprom_hint")
    button(root, 24, 406, 144, 58, "读取信息", "eeprom_read", size=19)
    button(root, 180, 406, 276, 58, "烧写并校验", "eeprom_write", ORANGE, INK, 21)
    disabled = visible_layer(root, 24, 406, 432, 58, "eeprom_operations_disabled", True)
    box(disabled, 0, 0, 144, 58, BG, 18, opacity=145)
    box(disabled, 156, 0, 276, 58, BG, 18, opacity=145)

    root = page("eeprom_picker_page", "选择模块")
    add("list", root, 24, 88, 432, 376, item_height=62, name="profile_list", row_template="profile_row", item_count=9, bg_color=BG)
    template = add("container", -1, 0, 0, 432, 62, template="profile_row", callback="eeprom_profile_select", bg_color=BG, radius=0)
    box(template, 0, 0, 432, 54, SURFACE, 16, callback="eeprom_profile_select")
    label(template, 14, 9, 36, 36, "A", 32, align="center", name="profile_row_icon", font="fonts/MosaicoModules.ttf", font_charset="ABCDEFGHI")
    label(template, 14, 9, 36, 36, "a", 32, "#D93630", align="center", name="profile_row_icon_accent", font="fonts/MosaicoModules.ttf", font_charset="abcdefghi")
    label(template, 64, 2, 320, 30, "摄像头模块", 21, name="profile_row_name", font_charset=TEXT_DOMAINS["eeprom_profile_name"])
    label(template, 64, 32, 320, 20, "左侧接口", 15, DIM, name="profile_row_slot", font_charset="左右侧接口请按实际插入位置已选择 · ")
    image(template, 400, 18, 16, 16, "chevron_surface")

    root = page("keys_page", "按键测试")
    label(root, 24, 84, 432, 30, "按住机身按键，观察反馈", 20, DIM)
    for i, (name, title) in enumerate([("boot", "BOOT 按键"), ("ai", "AI 按键")]):
        pane = box(root, 24 + i * 222, 124, 210, 176, radius=24)
        active = visible_layer(pane, 0, 0, 210, 176, "button_" + name + "_active", True)
        key_color = TEXT if name == "boot" else ORANGE
        box(active, 0, 0, 210, 176, "#00000000", 24, border_color=key_color, border_width=2)
        box(active, 177, 21, 9, 9, key_color, 5)
        label(pane, 20, 12, 170, 32, title, 24, bold=True)
        label(pane, 20, 48, 170, 22, "左下角" if name == "boot" else "右上角", 16, DIM)
        label(pane, 20, 84, 170, 34, "未按下", 24, bind="button_" + name)
        label(pane, 20, 132, 170, 28, "等待测试", 16, DIM, bind="button_" + name + "_result")
    label(root, 24, 326, 432, 28, "测试方法", 20, bold=True)
    label(root, 24, 366, 432, 28, "此页面仅测试机身按键", 18, DIM)
    label(root, 24, 400, 432, 28, "按下再放开，确认显示「未按下」", 18, DIM)
    label(root, 168, 442, 288, 24, "点左上角返回", 16, DIM, align="right")


def storage():
    root = page("storage_page", "存储空间")
    pane = box(root, 24, 88, 432, 244, WHITE, 24)
    label(pane, 24, 20, 240, 28, "可用空间", 19, "#656562")
    refresh = button(pane, 310, 12, 104, 48, "", "nand_refresh", WHITE, INK, radius=18)
    image(refresh, 8, 14, 20, 20, "refresh_paper", "nand_refresh")
    label(refresh, 36, 12, 60, 24, "刷新", 17, INK, callback="nand_refresh")
    label(pane, 24, 64, 384, 58, "--", 36, INK, bind="storage_free")
    label(pane, 24, 151, 72, 30, "已用", 18, "#656562")
    label(pane, 100, 148, 284, 36, "--", 24, INK, bind="storage_used")
    box(pane, 24, 202, 384, 10, "#D8D8D3", 5)
    box(pane, 24, 202, dynamic(1, 1, 384), 10, ORANGE, 5, name="storage_progress")
    label(root, 24, 348, 432, 28, "正在读取存储信息", 18, DIM, bind="storage_status")
    action = button(root, 24, 398, 432, 66, "", "storage_files", ORANGE, INK)
    image(action, 20, 21, 24, 24, "folder_orange", "storage_files")
    label(action, 60, 18, 310, 30, "查看文件信息", 21, INK, callback="storage_files")
    image(action, 388, 23, 20, 20, "arrow_orange", "storage_files")

    root = page("nand_page", "文件信息")
    label(root, 24, 88, 240, 48, "/nand", 17, DIM, bind="nand_path")
    button(root, 278, 88, 82, 48, "刷新", "nand_refresh", size=18)
    button(root, 374, 88, 82, 48, "上级", "nand_up", size=18)
    add("list", root, 24, 150, 432, 288, item_height=72, name="file_list", row_template="file_row", item_count=1, bg_color=BG)
    empty = visible_layer(root, 24, 150, 432, 288, "file_empty", True)
    box(empty, 0, 0, 432, 288, "#171717", 24)
    label(empty, 16, 101, 400, 34, "暂无文件", 24, align="center", bind="file_empty_message")
    label(empty, 16, 149, 400, 28, "点上方「刷新」重试", 17, DIM, align="center")
    label(root, 24, 448, 82, 24, "", 17, DIM, bind="nand_status")
    label(root, 106, 448, 350, 24, "仅展示信息 · 文件夹可点按进入", 16, DIM, align="right")
    template = add("container", -1, 0, 0, 432, 72, template="file_row", callback="file_select", bg_color=BG, radius=0)
    box(template, 0, 0, 432, 64, SURFACE, 18, callback="file_select")
    label(template, 16, 23, 30, 26, "01", 17, "#FF8D71", name="file_row_index", font_charset="0123456789")
    label(template, 60, 8, 330, 30, "device.txt", 18, name="file_row_text", font_charset=DATA_CHARSETS["file_name"])
    label(template, 60, 39, 330, 24, "128 B", 16, DIM, name="file_row_meta", font_charset=TEXT_DOMAINS["file_row_meta"])



def overlays():
    connected = visible_layer(-1, 280, 23, 22, 22, "usb_connected", True, name="usb_connected")
    add("image", connected, 0, 0, 22, 22, image="assets/icons/usb-22-white.png", codec="lossless")
    disconnected = visible_layer(-1, 280, 23, 22, 22, "usb_disconnected", True, name="usb_disconnected")
    add("image", disconnected, 0, 0, 22, 22, image="assets/icons/usb_off-22-grey.png", codec="lossless")
    box(-1, 0, 0, 480, 480, "#000000", 0, name="page_cover", opacity=dynamic(255, 0, 255))
    dialog = visible_layer(-1, 0, 0, 480, 480, "confirm_dialog", True)
    box(dialog, 0, 0, 480, 480, "#000000", 0, opacity=165)
    box(dialog, 24, 135, 432, 210, {"theme": "notice_dialog_bg"}, 24)
    notice_icon(dialog, 44, 156, 32, "confirm_glyph", 24, "notice_dialog_icon")
    label(dialog, 88, 153, 348, 38, "确认烧写？", 24, bold=True, bind="confirm_title")
    label(dialog, 44, 201, 392, 62, "", 19, DIM, bind="confirm_body")
    ok = visible_layer(dialog, 44, 276, 392, 56, "confirm_ok_button", True)
    button(ok, 0, 0, 392, 56, "确认", "confirm_cancel", ORANGE, INK, size=20)
    cancel = visible_layer(dialog, 44, 276, 180, 56, "confirm_cancel_button")
    cancel_button = button(cancel, 0, 0, 180, 56, "", "confirm_cancel", "#353535", size=20)
    label(cancel_button, 0, 0, 180, 56, "取消", 20, TEXT, align="center", bind="confirm_cancel_copy", callback="confirm_cancel")
    eeprom_gate = visible_layer(dialog, 256, 276, 180, 56, "confirm_eeprom_button")
    confirm = button(eeprom_gate, 0, 0, 180, 56, "", "confirm_eeprom", ORANGE, INK)
    label(confirm, 0, 0, 180, 56, "确认烧写", 20, INK, align="center", bind="confirm_action", callback="confirm_eeprom")
    saving = visible_layer(-1, 0, 0, 480, 480, "idea_dialog", True)
    box(saving, 0, 0, 480, 480, "#000000", 0, opacity=190)
    box(saving, 24, 96, 432, 304, {"theme": "notice_dialog_bg"}, 24)
    notice_icon(saving, 44, 118, 32, "idea_glyph", 24, "notice_dialog_icon")
    label(saving, 88, 114, 328, 40, "保存 IDEA", 24, TEXT, True)
    label(saving, 44, 172, 392, 84, "", 18, DIM, bind="idea_body")
    meter = visible_layer(saving, 44, 264, 392, 40, "idea_meter", True)
    add("progress", meter, 0, 24, 392, 12, name="idea_progress", min=0, max=100, bind="idea_progress", value=0, bg_color="#353535", fg_color=ORANGE, radius=6)
    label(meter, 0, -4, 392, 24, "0%", 17, TEXT, align="right", bind="idea_percent")
    recovery = visible_layer(saving, 44, 258, 392, 48, "idea_format_button", True)
    button(recovery, 0, 0, 392, 48, "格式化 NAND Flash", "idea_format", "#353535", TEXT, size=18)
    gate = visible_layer(saving, 44, 322, 180, 56, "idea_cancel_button")
    control = button(gate, 0, 0, 180, 56, "", "confirm_cancel", "#353535")
    label(control, 0, 0, 180, 56, "取消", 20, TEXT, align="center", bind="idea_cancel_copy", callback="confirm_cancel")
    gate = visible_layer(saving, 256, 322, 180, 56, "idea_save_button")
    control = button(gate, 0, 0, 180, 56, "", "confirm_idea", ORANGE, INK)
    label(control, 0, 0, 180, 56, "保存", 20, INK, align="center", bind="idea_save_copy", callback="confirm_idea")
    done = visible_layer(saving, 44, 322, 392, 56, "idea_done_button", True)
    button(done, 0, 0, 392, 56, "完成", "confirm_cancel", ORANGE, INK, size=20)
    toast = box(-1, 40, 77, 400, 42, {"theme": "notice_toast_bg"}, 12, bind="toast", bind_target="visible", hidden=True)
    notice_icon(toast, 10, 9, 24, "toast_glyph", 20, "notice_toast_icon")
    label(toast, 44, 0, 346, 42, "", 18, INK, bind="toast_text")
    for name, marker_x, marker_y, chip_x, chip_y, color in (
        ("ai", 340, 4, 328, 48, ORANGE),
        ("boot", 76, 468, 64, 428, TEXT),
    ):
        feedback = visible_layer(-1, 0, 0, 480, 480, "key_" + name + "_feedback", True)
        box(feedback, marker_x, marker_y, 64, 8, color, 4, name="key_" + name + "_marker")
        box(feedback, chip_x, chip_y, 88, 32, SURFACE, 16, border_color="#454545", border_width=1)
        label(feedback, chip_x, chip_y + 5, 88, 22, "", 16, TEXT, align="center", bind="key_" + name + "_copy")


def system_pages():
    root = page("settings_page", "设置")
    label(root, 20, 56, 160, 20, "仅此应用", 12, DIM)
    for name, y, title in (("brightness", 84, "屏幕亮度"), ("volume", 168, "音量")):
        card = box(root, 16, y, 448, 76, "#1B1B1B", 20)
        if name == "brightness":
            image(card, 18, 14, 24, 24, "sun")
        else:
            label(card, 14, 10, 32, 32, "K", 32, TEXT, align="center", font="fonts/MosaicoModules.ttf", font_charset="K")
        label(card, 56, 8, 130, 32, title, 22, bold=True)
        label(card, 186, 8, 96, 32, "80%" if name == "brightness" else "100%", 26, TEXT, align="right", bind="setting_" + name)
        label(card, 18, 44, 264, 24, "10–100%" if name == "brightness" else "0–100%", 16, DIM, bind="setting_" + name + "_hint")
        button(card, 294, 16, 62, 44, "−", "setting_" + name + "_down", size=26, radius=12)
        button(card, 368, 16, 62, 44, "+", "setting_" + name + "_up", size=26, radius=12)
    card = button(root, 16, 252, 448, 76, "", "setting_eco", "#1B1B1B", radius=20)
    label(card, 18, 8, 280, 32, "低功耗模式", 22, bold=True, callback="setting_eco")
    label(card, 18, 44, 330, 24, "深色卡片 · 亮度上限 30%", 16, DIM, callback="setting_eco")
    box(card, 358, 18, 72, 40, SURFACE, 20, callback="setting_eco")
    label(card, 358, 18, 72, 40, "关", 18, TEXT, align="center", bind="setting_eco_label", callback="setting_eco")
    # Vibe Mode's language entry; the row grammar matches the Help page.
    card = button(root, 16, 336, 448, 76, "", "setting_language", "#1B1B1B", radius=20)
    add("image", card, 11, 19, 38, 38, image="assets/icons/settings-language-38-cream.png", codec="lossless", callback="setting_language")
    label(card, 56, 8, 300, 32, "语言", 22, bold=True, callback="setting_language")
    label(card, 56, 44, 340, 24, "简体中文 · 与 Vibe Mode 同步", 16, DIM, callback="setting_language")
    image(card, 412, 30, 16, 16, "chevron", "setting_language")
    label(root, 136, 56, 155, 20, "DFS · 40–320 MHz", 12, DIM, bind="setting_dfs")
    label(root, 294, 56, 170, 20, "已保存", 12, DIM, bind="setting_saved", align="right")
    sleep = button(root, 16, 420, 268, 48, "", "setting_auto_sleep", "#1B1B1B", radius=15)
    label(sleep, 14, 0, 180, 48, "电池自动休眠", 18, TEXT, callback="setting_auto_sleep")
    label(sleep, 188, 0, 65, 48, "20 s", 18, TEXT, align="right", bind="setting_auto_sleep_value", callback="setting_auto_sleep")
    button(root, 294, 420, 170, 48, "测试息屏", "setting_sleep", WHITE, INK, 19, radius=15)

    # Same choices, geometry and selected cards as Vibe Mode 0.3.0.
    root = page("language_page", "语言", help_button=False)
    for i, (name, caption) in enumerate((("en", "English"), ("zh", "简体中文"))):
        y, callback = 104 + i * 100, "language_" + name
        button(root, 24, y, 432, 88, caption, callback, SURFACE, TEXT, 24, radius=20)
        selected = visible_layer(root, 0, 0, 480, 480, callback + "_selected", hidden=True)
        box(selected, 24, y, 432, 88, WHITE, 20, callback=callback)
        label(selected, 32, y, 416, 88, caption, 24, INK, bold=True, align="center", callback=callback)
    box(root, 28, 316, 424, 1, "#383838", 0)
    box(root, 28, 340, 4, 84, ORANGE, 0)
    label(root, 48, 332, 404, 96, "界面语言与 Vibe Mode 同步，\n切换后立即生效。", 20, DIM)

    # Vibe Mode 0.3.0 first-run language step; it has no back button and no
    # selected card because it only appears while no language exists. The
    # footnotes use the existing 20 px pack: a 22 px pack exceeds the UI budget.
    root = page("welcome_page")
    add("image", root, 180, 40, 120, 120, image="assets/hero_vibe-120.png", codec="lossless")
    label(root, 24, 172, 432, 40, "Choose Your Language", 28, bold=True, align="center")
    label(root, 24, 210, 432, 40, "选择语言", 28, DIM, align="center")
    for i, (name, caption) in enumerate((("en", "English"), ("zh", "简体中文"))):
        button(root, 24 + i * 222, 260, 210, 88, caption, "language_" + name, SURFACE, TEXT, 24, radius=20)
    label(root, 24, 368, 432, 30, "Change later in Settings.", 20, DIM, align="center")
    label(root, 24, 402, 432, 30, "之后可在「设置」里更改。", 20, DIM, align="center")

    root = page("sleep_page")
    button(root, 0, 0, 480, 480, "", "sleep_wake", "#000000", radius=0)
    box(root, 220, 86, 40, 3, "#D93630", 2)
    label(root, 24, 116, 432, 32, "息屏时长", 20, TEXT, align="center")
    label(root, 24, 170, 432, 60, "00:00:00", 44, TEXT, align="center", bind="sleep_time")
    label(root, 24, 250, 432, 32, "准备休眠…", 21, TEXT, align="center", bind="sleep_mode")
    label(root, 40, 298, 400, 48, "", 17, DIM, align="center", bind="sleep_detail")
    label(root, 24, 387, 432, 30, "AI 键 · 触屏 · USB 唤醒", 18, DIM, align="center")
    label(root, 24, 438, 432, 24, "电池休眠时，计时每 5 秒更新", 14, DIM, align="center")


def color_themes():
    """Share native GSP color slots; never duplicate the scene for OLED mode."""
    palette = {WHITE: "#181818", ORANGE: "#291B16", "#E5E5E1": "#282828", "#FAE5DA": "#38281F"}
    used = {}
    for obj in OBJECTS:
        if inside_template(obj["parent"]) or obj.get("template"):
            continue
        for field in ("bg_color",):
            color = obj.get(field)
            if not isinstance(color, str) or color not in palette:
                continue
            # Keep small orange indicators and the feedback red vivid.
            if field == "bg_color" and color == ORANGE and number_area(obj) < 2000:
                continue
            token = "oled_" + color[1:].lower()
            obj[field] = {"theme": token}
            used[token] = (color, palette[color])
    return used


def number_area(obj):
    return (obj["w"].get("default") if isinstance(obj["w"], dict) else obj["w"]) * (obj["h"].get("default") if isinstance(obj["h"], dict) else obj["h"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    check_text_domains()
    home()
    experience()
    faq()
    diagnostics()
    storage()
    system_pages()
    overlays()
    themes = color_themes()
    scene = dict(screen="factory", w=480, h=480, screen_bg=BG, font=FONT,
                 default_font_size=18, font_link="auto", font_max_bytes=544 * 1024, swipe=False,
                 themes={**{key: {"default": colors[0], "dynamic": True} for key, colors in themes.items()},
                         **{key: {"default": colors[2], "dynamic": True} for key, colors in HOME_COLORS.items()},
                         **{key: {"default": NOTICE_COLORS["info"][index], "dynamic": True} for key, index in (
                             ("notice_toast_bg", 1), ("notice_toast_icon", 0), ("notice_dialog_bg", 3),
                             ("notice_dialog_icon", 0))}}, objects=OBJECTS)
    output = json.dumps(scene, ensure_ascii=False, indent=2) + "\n"
    binding_lines = ["// Generated by tools/generate_factory_scene.py; do not edit.",
                     "static const struct { uint16_t bind; const char *source; } locale_bindings[] = {"]
    binding_lines += [f"    {{GSP_FACTORY_BIND_{bind.upper()}, {json.dumps(source, ensure_ascii=False)}}},"
                      for bind, source in LOCALIZED]
    binding_lines.append("};")
    catalog_lines = ["// Generated by tools/generate_factory_scene.py; do not edit.",
                     "static const translation_t translations[] = {"]
    catalog_lines += [f"    {{{json.dumps(source, ensure_ascii=False)}, {json.dumps(english, ensure_ascii=False)}}},"
                      for source, english in sorted(CATALOG.items(), key=lambda item: item[0].encode("utf-8"))]
    catalog_lines.append("};")
    theme_lines = ["// Generated by tools/generate_factory_scene.py; do not edit.",
                   "static const struct { gsp_property_key_t property; uint32_t normal, eco; } theme_colors[] = {"]
    theme_lines += [f"    {{GSP_FACTORY_PROP_KEY_{name.upper()}, 0x{normal[1:]}U, 0x{eco[1:]}U}}," for name, (normal, eco) in themes.items()]
    theme_lines.append("};")
    theme_lines.append("static const struct { gsp_property_key_t property; bool camera; uint32_t ready, ready_eco, inactive, inactive_eco; } home_theme_colors[] = {")
    theme_lines += [f"    {{GSP_FACTORY_PROP_KEY_{name.upper()}, {'true' if name.startswith('home_camera_') else 'false'}, " +
                    ", ".join(f"0x{color[1:]}U" for color in colors) + "}," for name, colors in HOME_COLORS.items()]
    theme_lines.append("};")
    theme_lines.append("static const struct { uint32_t accent, toast, toast_oled, panel; const char *glyph; } notice_styles[] = {")
    theme_lines += [f"    {{{', '.join(f'0x{color[1:]}U' for color in colors)}, {json.dumps(glyph, ensure_ascii=False)}}}, /* {level} */"
                    for (level, colors), glyph in zip(NOTICE_COLORS.items(), NOTICE_GLYPH)]
    theme_lines.append("};")
    theme_lines.append("static const uint16_t oled_text_layers[] = {")
    theme_lines += [f"    GSP_FACTORY_BIND_{name.upper()}," for name in ECO_LAYERS]
    theme_lines.append("};")
    theme_lines.append("static const struct { uint16_t normal, eco; } oled_text_binds[] = {")
    theme_lines += [f"    {{GSP_FACTORY_BIND_{normal.upper()}, GSP_FACTORY_BIND_{eco.upper()}}}," for normal, eco in ECO_TEXT]
    theme_lines.append("};")
    outputs = {UI / "main.json": output,
               ROOT / "components/app_factory/factory_theme.inc": "\n".join(theme_lines) + "\n",
               ROOT / "components/app_factory/factory_locale_bindings.inc": "\n".join(binding_lines) + "\n",
               ROOT / "components/app_factory/factory_locale_catalog.inc": "\n".join(catalog_lines) + "\n"}
    for path, content in outputs.items():
        if args.check:
            if not path.exists() or path.read_text() != content:
                raise SystemExit(f"Stale generated UI/locale file: {path}")
        else:
            path.write_text(content)
    print(f"Factory scene: {len(OBJECTS)} native objects")


if __name__ == "__main__":
    main()
