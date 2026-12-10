// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — in-app pairing QR scanner (CameraX + ZXing, both FOSS, no Play Services).
package org.kairos.agent.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.NotFoundException
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * Full-screen camera scanner for the desktop pairing QR. The desktop encodes the plain
 * `kairos://pair?...` link, so any QR containing it (or a JSON host/port/key object) is accepted.
 */
@Composable
fun QrScanScreen(onResult: (String) -> Unit, onCancel: () -> Unit) {
    val ctx = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    var granted by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.CAMERA) ==
                PackageManager.PERMISSION_GRANTED,
        )
    }
    var denied by remember { mutableStateOf(false) }
    var torch by remember { mutableStateOf(false) }
    var camera by remember { mutableStateOf<Camera?>(null) }
    var error by remember { mutableStateOf("") }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { ok ->
        granted = ok
        denied = !ok
    }
    val provider = remember { AtomicReference<ProcessCameraProvider?>(null) }
    val executor = remember { Executors.newSingleThreadExecutor() }
    val delivered = remember { AtomicBoolean(false) }

    LaunchedEffect(Unit) { if (!granted) launcher.launch(Manifest.permission.CAMERA) }
    DisposableEffect(Unit) {
        onDispose {
            runCatching { provider.get()?.unbindAll() }
            executor.shutdown()
        }
    }
    LaunchedEffect(torch) { runCatching { camera?.cameraControl?.enableTorch(torch) } }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        if (granted) {
            AndroidView(
                factory = { c ->
                    val view = PreviewView(c).apply {
                        scaleType = PreviewView.ScaleType.FILL_CENTER
                    }
                    val future = ProcessCameraProvider.getInstance(c)
                    future.addListener({
                        try {
                            val p = future.get()
                            provider.set(p)
                            val preview = Preview.Builder().build().also {
                                it.surfaceProvider = view.surfaceProvider
                            }
                            val analysis = ImageAnalysis.Builder()
                                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                                .build()
                            analysis.setAnalyzer(executor, QrAnalyzer { text ->
                                if (delivered.compareAndSet(false, true)) {
                                    ContextCompat.getMainExecutor(c).execute { onResult(text) }
                                }
                            })
                            p.unbindAll()
                            camera = p.bindToLifecycle(
                                lifecycleOwner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis,
                            )
                        } catch (e: Exception) {
                            error = "Camera failed: ${e.message}"
                        }
                    }, ContextCompat.getMainExecutor(c))
                    view
                },
                modifier = Modifier.fillMaxSize().testTag("qr_preview"),
            )
            Box(
                Modifier.align(Alignment.Center).padding(bottom = 60.dp)
                    .size(250.dp)
                    .border(2.dp, MaterialTheme.colorScheme.primary, RoundedCornerShape(24.dp)),
            )
            Text(
                "Point the camera at the pairing QR shown in KAIROS on the PC",
                color = Color.White,
                textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.align(Alignment.BottomCenter)
                    .padding(horizontal = 28.dp, vertical = 96.dp),
            )
            OutlinedButton(
                onClick = { torch = !torch },
                modifier = Modifier.align(Alignment.BottomCenter)
                    .padding(bottom = 36.dp).testTag("qr_torch"),
            ) { Text(if (torch) "Torch off" else "Torch on") }
        } else {
            Column(
                Modifier.align(Alignment.Center).padding(28.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Text(
                    if (denied) "Camera permission is needed to scan the pairing QR."
                    else "Allow camera access to scan the pairing QR.",
                    color = Color.White,
                    textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.bodyMedium,
                )
                Spacer(Modifier.height(12.dp))
                Button(onClick = { launcher.launch(Manifest.permission.CAMERA) },
                    modifier = Modifier.testTag("qr_permission")) { Text("Allow camera") }
            }
        }
        if (error.isNotEmpty()) {
            Text(
                error,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.align(Alignment.TopCenter).padding(top = 72.dp),
                style = MaterialTheme.typography.bodySmall,
            )
        }
        TextButton(
            onClick = onCancel,
            modifier = Modifier.align(Alignment.TopEnd).padding(8.dp).testTag("qr_cancel"),
        ) { Text("Close", color = Color.White) }
    }
}

/** Copies the Y plane into a tight buffer and decodes a QR code; reports the first hit only. */
private class QrAnalyzer(private val onText: (String) -> Unit) : ImageAnalysis.Analyzer {
    private val reader = MultiFormatReader().apply {
        setHints(
            mapOf(
                DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
                DecodeHintType.TRY_HARDER to true,
            ),
        )
    }

    override fun analyze(image: ImageProxy) {
        try {
            val width = image.width
            val height = image.height
            if (width <= 0 || height <= 0) return
            val plane = image.planes.firstOrNull() ?: return
            val buffer = plane.buffer
            val rowStride = plane.rowStride
            val pixelStride = plane.pixelStride
            val data = ByteArray(width * height)
            if (pixelStride == 1 && rowStride == width) {
                buffer.get(data, 0, minOf(data.size, buffer.remaining()))
            } else {
                val row = ByteArray(rowStride)
                var out = 0
                for (y in 0 until height) {
                    val start = y * rowStride
                    if (start >= buffer.limit()) break
                    buffer.position(start)
                    val length = minOf(rowStride, buffer.remaining())
                    buffer.get(row, 0, length)
                    var x = 0
                    while (x < width && out < data.size) {
                        val index = x * pixelStride
                        data[out++] = if (index < length) row[index] else 0
                        x++
                    }
                }
            }
            val source = PlanarYUVLuminanceSource(data, width, height, 0, 0, width, height, false)
            val result = reader.decodeWithState(BinaryBitmap(HybridBinarizer(source)))
            val text = result?.text
            if (!text.isNullOrBlank()) onText(text)
        } catch (_: NotFoundException) {
            // No QR in this frame; the next one will be analysed.
        } catch (_: Exception) {
            // Malformed frame (rotation/format); ignore and keep scanning.
        } finally {
            reader.reset()
            image.close()
        }
    }
}
