import io
import json
import os
import re
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD

import pytesseract
from PIL import Image, ImageTk
from pytesseract import Output

APP_TITLE = "APK Screen Translator"
GEMINI_MODEL = "gemini-2.5-flash"


def run_adb(args, timeout=45):
    try:
        p = subprocess.run(["adb", *args], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise RuntimeError("ADB를 찾을 수 없습니다. Android Platform Tools를 설치하고 PATH에 추가하세요.")
    if p.returncode:
        msg = p.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(msg or "ADB 명령이 실패했습니다.")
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
        self.root.geometry("1440x900")
        self.root.minsize(1000, 650)
        self.apk_path = ""
        self.image = None
        self.photo = None
        self.ocr_items = []
        self.selected = None
        self.notes = []
        self.api_key = tk.StringVar()
        self.status = tk.StringVar(value="ADB 기기 연결을 확인하세요.")
        self._build()
        self.root.after(500, self.refresh_devices)

    def _build(self):
        top = ttk.Frame(self.root, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="APK 파일 (드래그 앤 드롭 가능)").pack(side="left")
        self.apk_entry = ttk.Entry(top)
        self.apk_entry.pack(side="left", fill="x", expand=True, padx=8)
        self.apk_entry.drop_target_register(DND_FILES)
        self.apk_entry.dnd_bind("<<Drop>>", self.on_drop)
        ttk.Button(top, text="APK 선택", command=self.pick_apk).pack(side="left")
        ttk.Button(top, text="설치", command=self.install_apk).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="앱 실행", command=self.launch_app).pack(side="left", padx=6)

        bar = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="Gemini API 키").pack(side="left")
        ttk.Entry(bar, textvariable=self.api_key, show="*", width=34).pack(side="left", padx=8)
        ttk.Button(bar, text="화면 캡처 및 OCR", command=self.capture).pack(side="left")
        ttk.Button(bar, text="선택 문구 번역", command=self.translate_selected).pack(side="left", padx=6)
        ttk.Button(bar, text="기기 새로고침", command=self.refresh_devices).pack(side="left")

        self.device_label = ttk.Label(self.root, text="연결 기기: 확인 중", padding=(12, 0, 12, 8))
        self.device_label.pack(anchor="w")
        body = ttk.Panedwindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=5)
        left = ttk.Frame(body)
        right = ttk.Frame(body, padding=(10, 0, 0, 0))
        body.add(left, weight=6)
        body.add(right, weight=1)

        ttk.Label(left, text="APK 화면 미러링 — 숫자 위에서 Shift+클릭하면 옆에 테스트 팝업이 열립니다").pack(anchor="w")
        self.canvas = tk.Canvas(left, bg="#202124", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, pady=(5, 0))
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<Configure>", lambda _e: self.draw_image())

        ttk.Label(right, text="인식된 문구").pack(anchor="w")
        self.text_list = tk.Listbox(right, height=12, activestyle="dotbox")
        self.text_list.pack(fill="both", expand=True, pady=5)
        self.text_list.bind("<<ListboxSelect>>", self.on_list_select)
        ttk.Label(right, text="숫자를 Shift+클릭하면 해당 위치에 팝업이 열립니다.").pack(anchor="w", pady=(8, 3))
        self.note_list = tk.Listbox(right, height=10)
        self.note_list.pack(fill="both", expand=True, pady=6)
        self.popup = None
        self.proposed = tk.StringVar()

        status = ttk.Label(self.root, textvariable=self.status, relief="sunken", anchor="w", padding=5)
        status.pack(fill="x", side="bottom")

    def set_status(self, msg):
        self.root.after(0, self.status.set, msg)

    def on_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        if paths:
            path = paths[0]
            if path.lower().endswith(".apk") and os.path.isfile(path):
                self.apk_path = path
                self.apk_entry.delete(0, "end")
                self.apk_entry.insert(0, path)
                self.set_status("APK 파일 선택됨: " + os.path.basename(path))
            else:
                self.set_status("APK 파일만 드롭할 수 있습니다.")

    def pick_apk(self):
        path = filedialog.askopenfilename(filetypes=[("Android APK", "*.apk")])
        if path:
            self.apk_path = path
            self.apk_entry.delete(0, "end")
            self.apk_entry.insert(0, path)

    def refresh_devices(self):
        def work():
            try:
                out = run_adb(["devices"]).decode("utf-8", "replace")
                devices = [line.split()[0] for line in out.splitlines()[1:] if "\tdevice" in line]
                self.root.after(0, lambda: self.device_label.config(text="연결 기기: " + (", ".join(devices) if devices else "없음")))
                self.set_status("ADB 연결됨." if devices else "ADB 기기가 없습니다. 에뮬레이터를 켜거나 USB 디버깅을 허용하세요.")
            except Exception as e:
                self.set_status(str(e))
        threading.Thread(target=work, daemon=True).start()

    def install_apk(self):
        path = self.apk_entry.get().strip() or self.apk_path
        if not path or not os.path.isfile(path):
            messagebox.showwarning(APP_TITLE, "먼저 APK 파일을 선택하세요.")
            return
        def work():
            self.set_status("APK 설치 중…")
            try:
                out = run_adb(["install", "-r", path], timeout=180).decode("utf-8", "replace")
                self.set_status("설치 완료: " + out.strip())
            except Exception as e:
                self.set_status("설치 실패: " + str(e))
        threading.Thread(target=work, daemon=True).start()

    def launch_app(self):
        path = self.apk_entry.get().strip() or self.apk_path
        if not path or not os.path.isfile(path):
            messagebox.showwarning(APP_TITLE, "APK를 먼저 선택하세요.")
            return
        def work():
            try:
                p = subprocess.run(["aapt", "dump", "badging", path], capture_output=True, timeout=30)
                output = p.stdout.decode("utf-8", "replace")
                match = re.search(r"package: name='([^']+)'", output)
                if not match:
                    self.set_status("패키지명을 읽지 못했습니다. aapt(Android Build Tools)가 PATH에 있는지 확인하세요.")
                    return
                package = match.group(1)
                run_adb(["shell", "monkey", "-p", package, "1"], timeout=25)
                self.set_status("앱 실행 요청 완료: " + package)
                self.root.after(1800, self.start_live_preview)
            except Exception as e:
                self.set_status("앱 실행 실패: " + str(e))
        threading.Thread(target=work, daemon=True).start()

    def capture(self):
        def work():
            self.set_status("화면 캡처 및 OCR 처리 중…")
            try:
                raw = run_adb(["exec-out", "screencap", "-p"], timeout=30)
                img = Image.open(io.BytesIO(raw)).convert("RGB")
                data = pytesseract.image_to_data(img, output_type=Output.DICT)
                items = []
                for i, word in enumerate(data["text"]):
                    word = word.strip()
                    if word and int(data["conf"][i]) >= 25:
                        items.append({"text": word, "x": int(data["left"][i]), "y": int(data["top"][i]),
                                      "w": int(data["width"][i]), "h": int(data["height"][i])})
                self.image = img
                self.ocr_items = items
                self.root.after(0, self.populate_items)
                self.root.after(0, self.draw_image)
                key = self.api_key.get().strip()
                if key and items:
                    full_text = " ".join(item["text"] for item in items)
                    translated = gemini_translate(full_text, key)
                    self.root.after(0, lambda: messagebox.showinfo("화면 한국어 번역", translated))
                    self.set_status(f"OCR 및 Gemini 번역 완료: {len(items)}개 단어 인식")
                else:
                    self.set_status(f"OCR 완료: {len(items)}개 단어 인식 (Gemini 키를 입력하면 캡처 후 번역)")
            except Exception as e:
                self.set_status("캡처/OCR 실패: " + str(e))
        threading.Thread(target=work, daemon=True).start()

    def populate_items(self):
        self.text_list.delete(0, "end")
        for item in self.ocr_items:
            self.text_list.insert("end", item["text"])

    def draw_image(self):
        self.canvas.delete("all")
        if self.image is None:
            self.canvas.create_text(20, 20, text="ADB 화면 캡처를 실행하세요.", fill="white", anchor="nw")
            return
        cw, ch = max(self.canvas.winfo_width(), 1), max(self.canvas.winfo_height(), 1)
        scale = min(cw / self.image.width, ch / self.image.height)
        w, h = int(self.image.width * scale), int(self.image.height * scale)
        resized = self.image.resize((w, h))
        self.photo = ImageTk.PhotoImage(resized)
        self.offset = ((cw - w) // 2, (ch - h) // 2, scale)
        ox, oy, _ = self.offset
        self.canvas.create_image(ox, oy, image=self.photo, anchor="nw")
        for idx, item in enumerate(self.ocr_items):
            x1, y1 = ox + item["x"] * scale, oy + item["y"] * scale
            x2, y2 = x1 + item["w"] * scale, y1 + item["h"] * scale
            self.canvas.create_rectangle(x1, y1, x2, y2, outline="#38bdf8", width=1, tags=("ocr", str(idx)))

    def on_canvas_click(self, event):
        if self.image is None or not (event.state & 0x0001):
            return
        ox, oy, scale = self.offset
        ix, iy = (event.x - ox) / scale, (event.y - oy) / scale
        hits = [item for item in self.ocr_items if item["x"] <= ix <= item["x"] + item["w"]
                and item["y"] <= iy <= item["y"] + item["h"]]
        if hits:
            item = min(hits, key=lambda a: a["w"] * a["h"])
            self.select_item(item)
            self.open_value_popup(item, event.x_root, event.y_root)

    def on_list_select(self, _event):
        selection = self.text_list.curselection()
        if selection:
            self.select_item(self.ocr_items[selection[0]])

    def select_item(self, item):
        self.selected = item
        self.proposed.set(item["text"] if re.fullmatch(r"[-+]?\d[\d,.]*", item["text"]) else "")

    def open_value_popup(self, item, screen_x, screen_y):
        if self.popup is not None and self.popup.winfo_exists():
            self.popup.destroy()
        win = tk.Toplevel(self.root)
        self.popup = win
        win.title("선택한 숫자 테스트")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="화면에서 인식한 값").pack(anchor="w")
        ttk.Label(frame, text=item["text"], font=("맑은 고딕", 16, "bold")).pack(anchor="w", pady=(2, 10))
        ttk.Label(frame, text="테스트 메모 값 (게임에는 적용되지 않음)").pack(anchor="w")
        value = tk.StringVar(value=item["text"] if re.fullmatch(r"[-+]?\d[\d,.]*", item["text"]) else "")
        ttk.Entry(frame, textvariable=value, width=24).pack(fill="x", pady=6)
        def save_popup_note():
            proposed = value.get().strip()
            if not proposed:
                messagebox.showwarning(APP_TITLE, "메모할 값을 입력하세요.", parent=win)
                return
            self.notes.append((item["text"], proposed))
            self.note_list.insert("end", f'{item["text"]} → {proposed} (로컬 메모)')
            self.set_status("테스트 값 메모 저장 완료 — 게임에는 적용되지 않았습니다.")
            win.destroy()
            self.popup = None
        ttk.Button(frame, text="테스트 메모 저장", command=save_popup_note).pack(anchor="e", pady=(4, 0))
        win.update_idletasks()
        x = min(screen_x + 18, self.root.winfo_screenwidth() - win.winfo_width() - 12)
        y = min(screen_y + 12, self.root.winfo_screenheight() - win.winfo_height() - 50)
        win.geometry(f"+{max(8, x)}+{max(8, y)}")

    def start_live_preview(self):
        if getattr(self, "_live_preview_running", False):
            return
        self._live_preview_running = True
        self._live_preview_tick()

    def _live_preview_tick(self):
        if not self._live_preview_running:
            return
        def work():
            try:
                raw = run_adb(["exec-out", "screencap", "-p"], timeout=15)
                img = Image.open(io.BytesIO(raw)).convert("RGB")
                data = pytesseract.image_to_data(img, output_type=Output.DICT)
                items = []
                for i, word in enumerate(data["text"]):
                    word = word.strip()
                    if word and int(data["conf"][i]) >= 25:
                        items.append({"text": word, "x": int(data["left"][i]), "y": int(data["top"][i]),
                                      "w": int(data["width"][i]), "h": int(data["height"][i])})
                self.root.after(0, lambda: self._set_live_image(img, items))
            except Exception as e:
                self.set_status("실시간 화면 갱신 중단: " + str(e))
                self._live_preview_running = False
                return
            self.root.after(1000, self._live_preview_tick)
        threading.Thread(target=work, daemon=True).start()

    def _set_live_image(self, img, items):
        self.image = img
        self.ocr_items = items
        self.populate_items()
        self.draw_image()

    def save_note(self):
        if not self.selected:
            messagebox.showinfo(APP_TITLE, "먼저 OCR 문구를 선택하세요.")
            return
        original, proposed = self.selected["text"], self.proposed.get().strip()
        if not proposed:
            messagebox.showwarning(APP_TITLE, "메모할 테스트 값을 입력하세요.")
            return
        self.notes.append((original, proposed))
        self.note_list.insert("end", f"{original}  →  {proposed}  (로컬 메모)")
        self.set_status("테스트 값 메모 저장 완료 — 게임에는 적용되지 않았습니다.")

    def translate_selected(self):
        selection = self.text_list.curselection()
        if not selection:
            messagebox.showinfo(APP_TITLE, "번역할 OCR 문구를 선택하세요.")
            return
        key = self.api_key.get().strip()
        if not key:
            messagebox.showwarning(APP_TITLE, "Gemini API 키를 입력하세요.")
            return
        phrase = self.ocr_items[selection[0]]["text"]
        def work():
            try:
                translated = gemini_translate(phrase, key)
                self.root.after(0, lambda: messagebox.showinfo("한국어 번역", translated))
                self.set_status("번역 완료")
            except Exception as e:
                self.set_status("번역 실패: " + str(e))
        threading.Thread(target=work, daemon=True).start()


def main():
    tess = os.environ.get("TESSERACT_CMD")
    if tess:
        pytesseract.pytesseract.tesseract_cmd = tess
    root = TkinterDnD.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
