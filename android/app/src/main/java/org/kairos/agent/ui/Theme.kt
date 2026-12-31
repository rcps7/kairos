// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. A Material 3 theme that keeps the desktop
// KAIROS identity: dark panel surfaces, 1 px borders, fluorescent-green accents and
// monospace technical labels, with a clean light palette for daytime use.
package org.kairos.agent.ui

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// Desktop palette (kairos/gui/main_window.py): #0d1117 bg, #161b22 panels, #30363d borders,
// #00ff66 accent. Material colors are tuned slightly for contrast on OLED phone screens.
private val Green = Color(0xFF00E676)
private val GreenBright = Color(0xFF00FF66)
private val Cyan = Color(0xFF4DD0E1)
private val Red = Color(0xFFFF6B6B)

val KairosDark = darkColorScheme(
    primary = Green,
    onPrimary = Color(0xFF00210B),
    primaryContainer = Color(0xFF0A3D1F),
    onPrimaryContainer = Color(0xFF9DFFC4),
    secondary = Cyan,
    onSecondary = Color(0xFF00313A),
    secondaryContainer = Color(0xFF123A40),
    onSecondaryContainer = Color(0xFFB7F4FF),
    tertiary = Color(0xFFBD93F9),
    onTertiary = Color(0xFF2A0F45),
    tertiaryContainer = Color(0xFF3A2457),
    onTertiaryContainer = Color(0xFFE8D6FF),
    background = Color(0xFF0D1117),
    onBackground = Color(0xFFE6EDF3),
    surface = Color(0xFF161B22),
    onSurface = Color(0xFFE6EDF3),
    surfaceVariant = Color(0xFF1C2128),
    onSurfaceVariant = Color(0xFFA8B3C1),
    surfaceContainerLowest = Color(0xFF090C10),
    surfaceContainerLow = Color(0xFF161B22),
    surfaceContainer = Color(0xFF1A2029),
    surfaceContainerHigh = Color(0xFF1C2128),
    surfaceContainerHighest = Color(0xFF222933),
    outline = Color(0xFF30363D),
    outlineVariant = Color(0xFF262C34),
    error = Red,
    onError = Color(0xFF340000),
    errorContainer = Color(0xFF5C1A1A),
    onErrorContainer = Color(0xFFFFDAD6),
)

val KairosLight = lightColorScheme(
    primary = Color(0xFF067F45),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFD3F5E1),
    onPrimaryContainer = Color(0xFF00210F),
    secondary = Color(0xFF00707E),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFC4F0F6),
    onSecondaryContainer = Color(0xFF002A30),
    tertiary = Color(0xFF6B3FA0),
    onTertiary = Color.White,
    tertiaryContainer = Color(0xFFE9DDFF),
    onTertiaryContainer = Color(0xFF24005A),
    background = Color(0xFFF4F6F8),
    onBackground = Color(0xFF11151A),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF11151A),
    surfaceVariant = Color(0xFFE7ECF2),
    onSurfaceVariant = Color(0xFF4B5662),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFFFFFFF),
    surfaceContainer = Color(0xFFF3F6F9),
    surfaceContainerHigh = Color(0xFFECEFF4),
    surfaceContainerHighest = Color(0xFFE3E8EF),
    outline = Color(0xFFB9C2CD),
    outlineVariant = Color(0xFFDCE3EA),
    error = Color(0xFFB3261E),
)

private val KairosTypography = Typography().let { base ->
    base.copy(
        headlineSmall = base.headlineSmall.copy(
            fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp, fontSize = 23.sp),
        titleLarge = base.titleLarge.copy(
            fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
        titleSmall = base.titleSmall.copy(fontWeight = FontWeight.SemiBold),
        bodyLarge = base.bodyLarge.copy(lineHeight = 22.sp),
        bodyMedium = base.bodyMedium.copy(lineHeight = 20.sp),
        bodySmall = base.bodySmall.copy(lineHeight = 18.sp),
        labelLarge = base.labelLarge.copy(fontWeight = FontWeight.SemiBold),
        labelMedium = base.labelMedium.copy(fontWeight = FontWeight.SemiBold, letterSpacing = 0.4.sp),
        labelSmall = base.labelSmall.copy(
            fontFamily = FontFamily.Monospace, letterSpacing = 0.4.sp),
    )
}

/** Slightly crisper corners than stock Material: panels echo the desktop's 6 px boxes. */
private val KairosShapes = Shapes(
    extraSmall = RoundedCornerShape(4.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(10.dp),
    large = RoundedCornerShape(14.dp),
    extraLarge = RoundedCornerShape(18.dp),
)

/** Resolve "system" / "dark" / "light" against the OS setting. */
@Composable
fun resolveDarkTheme(mode: String): Boolean = when (mode.lowercase()) {
    "dark" -> true
    "light" -> false
    else -> isSystemInDarkTheme()
}

@Composable
fun KairosTheme(
    useDynamicColor: Boolean = false,
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    val ctx = LocalContext.current
    val colors = when {
        useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
            if (darkTheme) dynamicDarkColorScheme(ctx) else dynamicLightColorScheme(ctx)
        darkTheme -> KairosDark
        else -> KairosLight
    }
    MaterialTheme(colorScheme = colors, typography = KairosTypography, shapes = KairosShapes, content = content)
}

/** Accent used for the KAIROS wordmark and console headings. */
val KairosAccent: Color get() = GreenBright
