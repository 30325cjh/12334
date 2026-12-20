package com.mka.vrview

import android.app.*
import android.content.*
import android.graphics.*
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.*
import android.view.*
import android.widget.FrameLayout
import kotlin.math.max
import kotlin.math.min

class CaptureService : Service() {
    private var projection: MediaProjection? = null
    private var reader: ImageReader? = null
    private var display: VirtualDisplay? = null
    private var window: WindowManager? = null
    private var overlay: FrameLayout? = null
    private var view: CropView? = null
    private var offset = 0f
    private var dragging = false
    private var lastX = 0f
    private var screenW = 1
    private var screenH = 1

    override fun onBind(intent: Intent?) = null
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val channel = "vr_view"
        if (Build.VERSION.SDK_INT >= 26) {
            getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(channel, "VR View", NotificationManager.IMPORTANCE_LOW))
        }
        val notification = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, channel).setContentTitle("VR View 실행 중").setSmallIcon(android.R.drawable.ic_menu_view).build()
            else Notification.Builder(this).setContentTitle("VR View 실행 중").setSmallIcon(android.R.drawable.ic_menu_view).build()
        startForeground(7, notification)
        val dm = resources.displayMetrics
        screenW = dm.widthPixels; screenH = dm.heightPixels
        val data = intent?.getParcelableExtra<Intent>("data") ?: return START_NOT_STICKY
        val code = intent.getIntExtra("code", Activity.RESULT_CANCELED)
        val mgr = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        projection = mgr.getMediaProjection(code, data)
        reader = ImageReader.newInstance(screenW, screenH, PixelFormat.RGBA_8888, 3)
        display = projection?.createVirtualDisplay("VRViewCapture", screenW, screenH, dm.densityDpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader?.surface, null, null)
        showOverlay()
        reader?.setOnImageAvailableListener({ r ->
            val image = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                val plane = image.planes[0]
                val buffer = plane.buffer
                val pixelStride = plane.pixelStride
                val rowStride = plane.rowStride
                val rowPadding = rowStride - pixelStride * image.width
                val bmp = Bitmap.createBitmap(image.width + rowPadding / pixelStride, image.height, Bitmap.Config.ARGB_8888)
                bmp.copyPixelsFromBuffer(buffer)
                val cropped = Bitmap.createBitmap(bmp, 0, 0, image.width, image.height)
                bmp.recycle()
                runOnMain { view?.update(cropped) }
            } catch (_: Exception) { } finally { image.close() }
        }, Handler(Looper.getMainLooper()))
        return START_STICKY
    }
    private fun runOnMain(block: () -> Unit) = Handler(Looper.getMainLooper()).post(block)
    private fun showOverlay() {
        window = getSystemService(WINDOW_SERVICE) as WindowManager
        val v = CropView(this) { delta -> offset = (offset + delta).coerceIn(-screenW / 4f, screenW / 4f); view?.setOffset(offset) }
        view = v
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
            if (Build.VERSION.SDK_INT >= 26) WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY else WindowManager.LayoutParams.TYPE_PHONE,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        )
        overlay = FrameLayout(this).apply { addView(v, FrameLayout.LayoutParams(-1,-1)) }
        window?.addView(overlay, params)
    }
    override fun onDestroy() {
        try { window?.removeView(overlay) } catch (_: Exception) {}
        display?.release(); reader?.close(); projection?.stop()
        super.onDestroy()
    }
}

private class CropView(context: Context, val move: (Float) -> Unit) : View(context) {
    private val paint = Paint(Paint.FILTER_BITMAP_FLAG)
    private var bitmap: Bitmap? = null
    private var sourceOffset = 0f
    private var lastX = 0f
    private var rightDrag = false
    fun update(b: Bitmap) { val old = bitmap; bitmap = b; old?.recycle(); invalidate() }
    fun setOffset(v: Float) { sourceOffset = v; invalidate() }
    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val b = bitmap ?: return
        val half = b.width / 2f
        val center = (half / 2f + sourceOffset).coerceIn(0f, half)
        val left = (center - half / 2f).coerceIn(0f, b.width - half)
        val src = Rect(left.toInt(), 0, (left + half).toInt(), b.height)
        canvas.drawBitmap(b, src, Rect(0,0,width,height), paint)
    }
    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { lastX = e.x; rightDrag = e.buttonState and MotionEvent.BUTTON_SECONDARY != 0; return true }
            MotionEvent.ACTION_MOVE -> {
                if (e.buttonState and MotionEvent.BUTTON_SECONDARY != 0 || rightDrag) {
                    val dx = e.x - lastX; move(-dx); lastX = e.x
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { rightDrag = false; return true }
        }
        return true
    }
}
