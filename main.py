import io
import json
import os
import re
import subprocess
import threading
import struct
import zipfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD

import pytesseract
from PIL import Image, ImageTk
from pytesseract import Output



def _read_length8(data, pos):
    first = data[pos]
    if first & 0x80:
        return ((first & 0x7F) << 8) | data[pos + 1], pos + 2
    return first, pos + 1


def _read_length16(data, pos):
    first = struct.unpack_from("<H", data, pos)[0]
    if first & 0x8000:
        second = struct.unpack_from("<H", data, pos + 2)[0]
        return ((first & 0x7FFF) << 16) | second, pos + 4
    return first, pos + 2


def apk_package_name(apk_path):
    """Read the package attribute from Android's binary XML manifest without aapt."""
    with zipfile.ZipFile(apk_path, "r") as archive:
        data = archive.read("AndroidManifest.xml")

    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != 0x0003:
        raise RuntimeError("APK의 AndroidManifest.xml 형식이 올바르지 않습니다.")

    strings = []
    offset = 8
    while offset + 8 <= len(data):
        chunk_type, header_size, chunk_size = struct.unpack_from("<HHI", data, offset)
        if chunk_size < 8 or offset + chunk_size > len(data):
            break

        if chunk_type == 0x0001:  # RES_STRING_POOL_TYPE
            string_count, style_count, flags, strings_start, _styles_start = struct.unpack_from(
                "<IIIII", data, offset + 8
            )
            offsets_pos = offset + header_size
            is_utf8 = bool(flags & 0x100)
            for i in range(string_count):
                rel = struct.unpack_from("<I", data, offsets_pos + 4 * i)[0]
                pos = offset + strings_start + rel
                if is_utf8:
                    _chars, pos = _read_length8(data, pos)
                    byte_count, pos = _read_length8(data, pos)
                    value = data[pos:pos + byte_count].decode("utf-8", "replace")
                else:
                    char_count, pos = _read_length16(data, pos)
                    value = data[pos:pos + char_count * 2].decode("utf-16le", "replace")
                strings.append(value)

        elif chunk_type == 0x0102 and strings:  # RES_XML_START_ELEMENT_TYPE
            ext = offset + 16
            if ext + 20 <= offset + chunk_size:
                name_idx = struct.unpack_from("<I", data, ext + 4)[0]
                attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, ext + 8)
                tag = strings[name_idx] if name_idx < len(strings) else ""
                if tag == "manifest":
                    attrs = ext + attr_start
                    for i in range(attr_count):
                        pos = attrs + i * attr_size
                        if pos + 20 > offset + chunk_size:
                            break
                        attr_name = struct.unpack_from("<I", data, pos + 4)[0]
                        raw_value = struct.unpack_from("<I", data, pos + 8)[0]
                        value_type = data[pos + 15]
                        typed_value = struct.unpack_from("<I", data, pos + 16)[0]
                        if attr_name < len(strings) and strings[attr_name] == "package":
                            if raw_value != 0xFFFFFFFF and raw_value < len(strings):
                                return strings[raw_value]
                            if value_type == 0x03 and typed_value < len(strings):
                                return strings[typed_value]
        offset += chunk_size

    raise RuntimeError("APK 매니페스트에서 패키지 이름을 찾지 못했습니다.")

APP_TITLE = "APK Screen Translator"
GEMINI_MODEL = "gemini-2.5-flash"


def run_adb(args, timeout=45):
    try:
        p = subprocess.run(["adb", *args], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise RuntimeError("ADB를 찾을 수 없습니다. Android Platform Tools를 설치하고 PATH에 추가하세요.")
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf-8", "replace").strip() or "ADB 명령이 실패했습니다.")
    return p.stdout


def gemini_translate(text, api_key):
    import urllib.request
    prompt = ("Translate the following game/app UI text into natural Korean. "
              "Keep names, numbers, placeholders, and line breaks. Return only the translation.\n\n" + text)
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={api_key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1280x800")
        self.root.minsize(800, 500)
        self.apk_path = ""
        self.image = None
        self.photo = None
        self.ocr_items = []
        self.notes = []
        self.api_key = tk.StringVar()
        self.status = tk.StringVar(value="APK를 이 창 어디에나 끌어다 놓으세요.")
        self.live_running = False
        self.view = "setup"
        self._build()
        # Register the whole application window, not just a small text field.
        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self.on_drop)
        self.root.bind("<Escape>", self.show_setup)
        self.root.bind("<F11>", self.toggle_fullscreen)
        self.root.after(500, self.refresh_devices)

    def _build(self):
        self.setup = ttk.Frame(self.root, padding=22)
        self.setup.pack(fill="both", expand=True)
        ttk.Label(self.setup, text="APK Screen Translator", font=("맑은 고딕", 22, "bold")).pack(anchor="w")
        ttk.Label(self.setup, text="APK를 창의 어느 곳에나 끌어다 놓거나 파일 선택을 누르세요.").pack(anchor="w", pady=(8, 18))
        drop = tk.Label(self.setup, text="여기에 APK 파일을 드롭", relief="ridge", borderwidth=2,
                        font=("맑은 고딕", 18), bg="#202124", fg="white", height=7)
        drop.pack(fill="both", expand=True, pady=(0, 16))
        drop.drop_target_register(DND_FILES)
        drop.dnd_bind("<<Drop>>", self.on_drop)
        row = ttk.Frame(self.setup)
        row.pack(fill="x")
        ttk.Button(row, text="APK 파일 선택", command=self.pick_apk).pack(side="left")
        ttk.Button(row, text="설치 후 실행", command=self.install_and_launch).pack(side="left", padx=8)
        ttk.Label(row, textvariable=self.status).pack(side="left", padx=12)
        keyrow = ttk.Frame(self.setup)
        keyrow.pack(fill="x", pady=(18, 0))
        ttk.Label(keyrow, text="Gemini API 키").pack(side="left")
        ttk.Entry(keyrow, textvariable=self.api_key, show="*", width=55).pack(side="left", padx=10)
        ttk.Label(keyrow, text="키 발급: aistudio.google.com/app/apikey").pack(side="left")
        ttk.Label(self.setup, text="실행 화면에서는 이 설정 화면이 숨겨집니다. ESC를 누르면 설정으로 돌아옵니다.",
                  foreground="#666").pack(anchor="w", pady=(12, 0))

        self.screen = tk.Frame(self.root, bg="#000000")
        self.canvas = tk.Canvas(self.screen, bg="#000000", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<Configure>", lambda _e: self.draw_image())
        self.screen.drop_target_register(DND_FILES)
        self.screen.dnd_bind("<<Drop>>", self.on_drop)

    def set_status(self, msg):
        self.root.after(0, self.status.set, msg)

    def on_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        path = next((p for p in paths if p.lower().endswith(".apk") and os.path.isfile(p)), None)
        if not path:
            self.set_status("드롭한 파일에서 APK를 찾지 못했습니다.")
            return
        self.apk_path = path
        self.set_status("APK 감지: " + os.path.basename(path) + " — 설치 및 실행 중")
        self.install_and_launch()

    def pick_apk(self):
        path = filedialog.askopenfilename(filetypes=[("Android APK", "*.apk")])
        if path:
            self.apk_path = path
            self.set_status("선택됨: " + os.path.basename(path))

    def refresh_devices(self):
        def work():
            try:
                out = run_adb(["devices"]).decode("utf-8", "replace")
                devices = [line.split()[0] for line in out.splitlines()[1:] if "\tdevice" in line]
                self.set_status("ADB 연결됨: " + ", ".join(devices) if devices else
                                "ADB 기기가 없습니다. 에뮬레이터를 켜거나 USB 디버깅을 허용하세요.")
            except Exception as e:
                self.set_status(str(e))
        threading.Thread(target=work, daemon=True).start()

    def install_and_launch(self):
        path = self.apk_path
        if not path or not os.path.isfile(path):
            messagebox.showwarning(APP_TITLE, "먼저 APK를 선택하거나 창에 드롭하세요.")
            return
        def work():
            try:
                self.set_status("APK 설치 중…")
                out = run_adb(["install", "-r", path], timeout=240).decode("utf-8", "replace")
                if "success" not in out.lower():
                    raise RuntimeError(out.strip() or "APK 설치가 완료되지 않았습니다.")
                package = apk_package_name(path)
                run_adb(["shell", "monkey", "-p", package, "1"], timeout=30)
                self.root.after(0, self.show_screen)
                self.set_status("앱 실행됨 — ESC: 설정 화면 / Shift+클릭: 숫자 테스트 메모")
            except Exception as e:
                self.set_status("설치/실행 실패: " + str(e))
        threading.Thread(target=work, daemon=True).start()

    def show_screen(self):
        self.setup.pack_forget()
        self.screen.pack(fill="both", expand=True)
        self.view = "screen"
        self.root.state("zoomed")
        self.root.attributes("-fullscreen", True)
        self.live_running = True
        self._live_preview_tick()

    def show_setup(self, _event=None):
        if self.view == "screen":
            self.live_running = False
            self.root.attributes("-fullscreen", False)
            self.screen.pack_forget()
            self.setup.pack(fill="both", expand=True)
            self.view = "setup"
        return "break"

    def toggle_fullscreen(self, _event=None):
        if self.view == "screen":
            self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))
        return "break"

    def _live_preview_tick(self):
        if not self.live_running:
            return
        def work():
            try:
                raw = run_adb(["exec-out", "screencap", "-p"], timeout=20)
                img = Image.open(io.BytesIO(raw)).convert("RGB")
                data = pytesseract.image_to_data(img, output_type=Output.DICT)
                items = []
                for i, word in enumerate(data["text"]):
                    word = word.strip()
                    try:
                        conf = float(data["conf"][i])
                    except (ValueError, TypeError):
                        conf = -1
                    if word and conf >= 25:
                        items.append({"text": word, "x": int(data["left"][i]), "y": int(data["top"][i]),
                                      "w": int(data["width"][i]), "h": int(data["height"][i])})
                self.root.after(0, lambda: self._set_live_image(img, items))
            except Exception as e:
                self.set_status("화면 캡처 실패: " + str(e))
            if self.live_running:
                self.root.after(850, self._live_preview_tick)
        threading.Thread(target=work, daemon=True).start()

    def _set_live_image(self, img, items):
        self.image, self.ocr_items = img, items
        self.draw_image()

    def draw_image(self):
        if not hasattr(self, "canvas"):
            return
        self.canvas.delete("all")
        if self.image is None:
            self.canvas.create_text(24, 24, text="기기 화면을 불러오는 중…", fill="white", anchor="nw")
            return
        cw, ch = max(self.canvas.winfo_width(), 1), max(self.canvas.winfo_height(), 1)
        # Fill the entire available window; keep the source aspect ratio.
        scale = max(cw / self.image.width, ch / self.image.height)
        w, h = int(self.image.width * scale), int(self.image.height * scale)
        resized = self.image.resize((w, h))
        self.photo = ImageTk.PhotoImage(resized)
        ox, oy = (cw - w) // 2, (ch - h) // 2
        self.offset = (ox, oy, scale)
        self.canvas.create_image(ox, oy, image=self.photo, anchor="nw")
        for item in self.ocr_items:
            x1, y1 = ox + item["x"] * scale, oy + item["y"] * scale
            x2, y2 = x1 + item["w"] * scale, y1 + item["h"] * scale
            self.canvas.create_rectangle(x1, y1, x2, y2, outline="#38bdf8", width=1)

    def on_canvas_click(self, event):
        if self.image is None or not (event.state & 0x0001):
            return
        ox, oy, scale = self.offset
        ix, iy = (event.x - ox) / scale, (event.y - oy) / scale
        hits = [it for it in self.ocr_items if it["x"] <= ix <= it["x"] + it["w"]
                and it["y"] <= iy <= it["y"] + it["h"]]
        if hits:
            item = min(hits, key=lambda a: a["w"] * a["h"])
            self.open_value_popup(item, event.x_root, event.y_root)

    def open_value_popup(self, item, sx, sy):
        win = tk.Toplevel(self.root)
        win.title("선택한 숫자 테스트")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="OCR 인식 값").pack(anchor="w")
        ttk.Label(frame, text=item["text"], font=("맑은 고딕", 16, "bold")).pack(anchor="w", pady=(2, 10))
        ttk.Label(frame, text="테스트 메모 값 (게임 내부 값은 변경되지 않음)").pack(anchor="w")
        value = tk.StringVar(value=item["text"] if re.fullmatch(r"[-+]?\d[\d,.]*", item["text"]) else "")
        ttk.Entry(frame, textvariable=value, width=24).pack(fill="x", pady=6)
        def save():
            proposed = value.get().strip()
            if not proposed:
                messagebox.showwarning(APP_TITLE, "메모할 값을 입력하세요.", parent=win)
                return
            self.notes.append((item["text"], proposed))
            self.set_status(f"로컬 테스트 메모 저장: {item['text']} → {proposed}")
            win.destroy()
        ttk.Button(frame, text="메모 저장", command=save).pack(anchor="e")
        win.update_idletasks()
        x = min(sx + 16, self.root.winfo_screenwidth() - win.winfo_width() - 8)
        y = min(sy + 12, self.root.winfo_screenheight() - win.winfo_height() - 8)
        win.geometry(f"+{max(8, x)}+{max(8, y)}")


def main():
    tess = os.environ.get("TESSERACT_CMD")
    if tess:
        pytesseract.pytesseract.tesseract_cmd = tess
    root = TkinterDnD.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
