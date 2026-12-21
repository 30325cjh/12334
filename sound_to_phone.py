# -*- coding: utf-8 -*-
"""
Sound to Phone - Windows system-audio streamer.
Run this file, scan the QR code with a phone on the same Wi-Fi, then tap Play.
"""
import sys
import subprocess
import importlib.util

PACKAGES = {
    "numpy": "numpy",
    "soundcard": "SoundCard",
    "aiohttp": "aiohttp",
    "qrcode": "qrcode[pil]",
    "PIL": "Pillow",
}

def ensure_packages():
    missing = [pip_name for module, pip_name in PACKAGES.items()
               if importlib.util.find_spec(module) is None]
    if missing:
        print("필요한 라이브러리를 설치합니다:", ", ".join(missing))
        subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])

ensure_packages()

import asyncio
import socket
import threading
import tkinter as tk
from tkinter import messagebox
import numpy as np
import soundcard as sc
from aiohttp import web
import qrcode
from PIL import Image, ImageTk

HOST = "0.0.0.0"
SAMPLE_RATE = 48000
CHUNK_FRAMES = 960
PORTS = range(8765, 8786)

PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>노트북 사운드 받기</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#101827;color:#f4f7fb;font-family:system-ui,sans-serif}
main{width:min(92vw,440px);padding:28px;border:1px solid #334155;border-radius:24px;background:#1e293b;text-align:center}
h1{font-size:25px;margin:4px 0 12px}p{color:#cbd5e1;line-height:1.55}
button{border:0;border-radius:14px;padding:15px 28px;background:#38bdf8;color:#082f49;font-size:18px;font-weight:700}
button:disabled{opacity:.5}#status{margin-top:18px;min-height:24px;color:#7dd3fc}
small{display:block;color:#94a3b8;margin-top:22px}
</style></head><body><main>
<h1>노트북 사운드</h1><p>버튼을 누르면 노트북에서 재생되는 소리가 이 휴대폰으로 전달됩니다.</p>
<button id="play">▶ 재생 시작</button><div id="status">연결 대기 중</div>
<small>휴대폰과 노트북이 같은 Wi-Fi에 연결되어 있어야 합니다.</small>
</main>
<script>
const btn=document.getElementById('play'),statusEl=document.getElementById('status');
let ws=null,ctx=null,playing=false,nextTime=0;
function stop(){playing=false;if(ws){ws.close();ws=null}if(ctx){ctx.close();ctx=null}btn.textContent='▶ 재생 시작';statusEl.textContent='중지됨'}
btn.onclick=async()=>{
 if(playing){stop();return}
 try{
  ctx=new (window.AudioContext||window.webkitAudioContext)({sampleRate:48000});
  await ctx.resume();
  ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/audio');
  ws.binaryType='arraybuffer';
  ws.onopen=()=>{playing=true;nextTime=ctx.currentTime+0.18;btn.textContent='■ 재생 중지';statusEl.textContent='노트북 소리를 받고 있습니다.'};
  ws.onmessage=e=>{
   if(!ctx||!playing)return;
   const pcm=new Int16Array(e.data),frames=pcm.length/2;
   const buffer=ctx.createBuffer(2,frames,48000),left=buffer.getChannelData(0),right=buffer.getChannelData(1);
   for(let i=0;i<frames;i++){left[i]=pcm[i*2]/32768;right[i]=pcm[i*2+1]/32768}
   const node=ctx.createBufferSource();node.buffer=buffer;node.connect(ctx.destination);
   const start=Math.max(nextTime,ctx.currentTime+0.025);node.start(start);nextTime=start+buffer.duration;
  };
  ws.onerror=()=>{statusEl.textContent='연결 오류: 노트북 앱과 Wi-Fi를 확인하세요.';stop()};
  ws.onclose=()=>{if(playing){statusEl.textContent='연결이 종료되었습니다.';stop()}};
 }catch(err){statusEl.textContent='오디오 시작 실패: '+err.message;stop()}
};
</script></body></html>"""

class SoundToPhoneApp:
    def __init__(self, root):
        self.root = root
        self.root.title("노트북 사운드 → 휴대폰")
        self.root.geometry("440x590")
        self.root.resizable(False, False)
        self.server_thread = None
        self.loop = None
        self.stop_async = None
        self.server_ready = threading.Event()
        self.server_error = None
        self.port = None
        self.url = None
        self.qr_photo = None

        tk.Label(root, text="노트북 사운드 공유", font=("맑은 고딕", 18, "bold")).pack(pady=(18, 4))
        tk.Label(root, text="휴대폰 카메라로 QR 코드를 스캔하세요.", font=("맑은 고딕", 10)).pack()
        self.qr_label = tk.Label(root, text="서버 시작 중...", width=34, height=18)
        self.qr_label.pack(pady=12)
        self.url_label = tk.Label(root, text="", font=("맑은 고딕", 10), fg="#1769aa", wraplength=400)
        self.url_label.pack(pady=4)
        self.status = tk.Label(root, text="같은 Wi-Fi에 연결되어 있어야 합니다.", font=("맑은 고딕", 10))
        self.status.pack(pady=8)
        tk.Button(root, text="종료", command=self.close, width=16).pack(pady=10)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self.start_server)

    def local_ip(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
        finally:
            s.close()

    def start_server(self):
        self.server_thread = threading.Thread(target=self.server_worker, daemon=True)
        self.server_thread.start()
        if not self.server_ready.wait(timeout=8):
            messagebox.showerror("오류", "서버 시작 시간이 초과되었습니다.")
            return
        if self.server_error:
            messagebox.showerror("서버 오류", str(self.server_error))
            return
        self.url = f"http://{self.local_ip()}:{self.port}/"
        qr = qrcode.QRCode(box_size=8, border=3)
        qr.add_data(self.url)
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        image.thumbnail((310, 310))
        self.qr_photo = ImageTk.PhotoImage(image)
        self.qr_label.configure(image=self.qr_photo, text="")
        self.url_label.configure(text=self.url)
        self.status.configure(text="실행 중 · 휴대폰에서 QR 코드를 스캔하세요.")

    def server_worker(self):
        async def main():
            self.loop = asyncio.get_running_loop()
            app = web.Application()
            app.router.add_get("/", lambda request: web.Response(text=PAGE, content_type="text/html"))
            app.router.add_get("/audio", self.audio_socket)
            runner = web.AppRunner(app)
            await runner.setup()
            site = None
            last_error = None
            for port in PORTS:
                try:
                    site = web.TCPSite(runner, HOST, port)
                    await site.start()
                    self.port = port
                    break
                except OSError as exc:
                    last_error = exc
            if site is None:
                await runner.cleanup()
                raise RuntimeError(f"사용 가능한 포트가 없습니다: {last_error}")
            self.stop_async = asyncio.Event()
            self.server_ready.set()
            await self.stop_async.wait()
            await runner.cleanup()
        try:
            asyncio.run(main())
        except Exception as exc:
            self.server_error = exc
            self.server_ready.set()

    async def audio_socket(self, request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        try:
            speaker = sc.default_speaker()
            loopback = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            while not ws.closed:
                samples = await asyncio.to_thread(
                    loopback.record, numframes=CHUNK_FRAMES,
                    samplerate=SAMPLE_RATE, channels=2
                )
                samples = np.asarray(samples, dtype=np.float32)
                if samples.ndim == 1:
                    samples = np.column_stack((samples, samples))
                if samples.shape[1] == 1:
                    samples = np.repeat(samples, 2, axis=1)
                pcm = (np.clip(samples[:, :2], -1.0, 1.0) * 32767).astype("<i2")
                await ws.send_bytes(pcm.tobytes())
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        except Exception as exc:
            print("오디오 캡처 오류:", exc)
            await ws.close(message=b"audio capture error")
        finally:
            await ws.close()
        return ws

    def close(self):
        if self.loop and self.stop_async:
            self.loop.call_soon_threadsafe(self.stop_async.set)
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = SoundToPhoneApp(root)
    root.mainloop()
