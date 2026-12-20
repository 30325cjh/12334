package com.mka.vrview

import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.widget.*

class MainActivity : Activity() {
    private val requestCapture = 4102
    private lateinit var apps: Spinner
    private val entries = mutableListOf<Pair<String, String>>()
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(24,24,24,24); gravity = Gravity.CENTER_HORIZONTAL }
        root.addView(TextView(this).apply { text = "VR View — SBS → 일반 화면"; textSize = 22f })
        root.addView(TextView(this).apply { text = "앱을 고른 뒤 화면 캡처를 허용하세요. 선택한 앱을 실행하면 좌측 눈 화면을 큰 화면으로 띄웁니다."; textSize = 14f; setPadding(0,16,0,16) })
        apps = Spinner(this)
        loadApps()
        root.addView(apps)
        val start = Button(this).apply { text = "선택한 앱 실행 및 VR 화면 보기"; setOnClickListener { begin() } }
        root.addView(start)
        root.addView(TextView(this).apply { text = "우클릭 드래그: 좌우 시점 이동 / 오버레이를 길게 누르면 이동"; setPadding(0,16,0,0) })
        setContentView(root)
    }
    private fun loadApps() {
        val pm = packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        pm.queryIntentActivities(intent, 0).forEach {
            val p = it.activityInfo.packageName
            if (p != packageName) entries.add(p to it.loadLabel(pm).toString())
        }
        entries.sortBy { it.second.lowercase() }
        apps.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, entries.map { it.second })
    }
    private fun begin() {
        if (!Settings.canDrawOverlays(this)) {
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            Toast.makeText(this, "다시 앱으로 돌아와 실행 버튼을 눌러주세요.", Toast.LENGTH_LONG).show()
            return
        }
        val mgr = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        startActivityForResult(mgr.createScreenCaptureIntent(), requestCapture)
    }
    @Deprecated("Legacy result callback required for MediaProjection consent")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == requestCapture && resultCode == RESULT_OK && data != null) {
            val pkg = entries.getOrNull(apps.selectedItemPosition)?.first ?: return
            val launch = packageManager.getLaunchIntentForPackage(pkg)
            if (launch != null) {
                val svc = Intent(this, CaptureService::class.java).putExtra("code", resultCode).putExtra("data", data).putExtra("package", pkg)
                startForegroundService(svc)
                startActivity(launch)
                finish()
            }
        }
    }
}
