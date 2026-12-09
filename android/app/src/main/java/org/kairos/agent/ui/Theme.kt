// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. A polished Material 3 theme with light/dark
// and the desktop KAIROS fluorescent-green accent. Optionally follows system colours.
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

// Brand palette (desktop KAIROS: fluorescent green on a near-black surface).
private val Green = Color(0xFF00E676)
private val GreenDark = Color(0xFF0A3D1F)
private val Cyan = Color(0xFF4DD0E1)

val KairosDark = darkColorScheme(
    primary = Green,
    onPrimary = Color(0xFF00300F),
    primaryContainer = GreenDark,
    onPrimaryContainer = Color(0xFF9DFFC4),
    secondary = Cyan,
    onSecondary = Color(0xFF00313A),
    secondaryContainer = Color(0xFF123A40),
    onSecondaryContainer = Color(0xFFB7F4FF),
    tertiary = Color(0xFFBD93F9),
    onTertiary = Color(0xFF2A0F45),
    tertiaryContainer = Color(0xFF3A2457),
    onTertiaryContainer = Color(0xFFE8D6FF),
    background = Color(0xFF0E1116),
    onBackground = Color(0xFFE6EDF3),
    surface = Color(0xFF151A21),
    onSurface = Color(0xFFE6EDF3),
    surfaceVariant = Color(0xFF1D242E),
    onSurfaceVariant = Color(0xFFB6C2CF),
    surfaceContainerLowest = Color(0xFF0B0E12),
    surfaceContainerLow = Color(0xFF12171D),
    surfaceContainer = Color(0xFF171D25),
    surfaceContainerHigh = Color(0xFF1D242E),
    surfaceContainerHighest = Color(0xFF242C37),
    outline = Color(0xFF3A4452),
    outlineVariant = Color(0xFF262E39),
    error = Color(0xFFFF6B6B),
    onError = Color(0xFF340000),
    errorContainer = Color(0xFF5C1A1A),
    onErrorContainer = Color(0xFFFFDAD6),
)

val KairosLight = lightColorScheme(
    primary = Color(0xFF00864A),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFA6F4C5),
    onPrimaryContainer = Color(0xFF00210F),
    secondary = Color(0xFF00707E),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFC4F0F6),
    onSecondaryContainer = Color(0xFF002A30),
    tertiary = Color(0xFF6B3FA0),
    onTertiary = Color.White,
    tertiaryContainer = Color(0xFFE9DDFF),
    onTertiaryContainer = Color(0xFF24005A),
    background = Color(0xFFF6F8FA),
    onBackground = Color(0xFF11151A),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF11151A),
    surfaceVariant = Color(0xFFE7ECF2),
    onSurfaceVariant = Color(0xFF414B57),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFF7F9FB),
    surfaceContainer = Color(0xFFF0F3F7),
    surfaceContainerHigh = Color(0xFFE9EEF4),
    surfaceContainerHighest = Color(0xFFE2E8F0),
    outline = Color(0xFFB9C2CD),
    outlineVariant = Color(0xFFDCE3EA),
    error = Color(0xFFB3261E),
)

private val KairosTypography = Typography().let { base ->
    base.copy(
        headlineSmall = base.headlineSmall.copy(fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp),
        titleLarge = base.titleLarge.copy(fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
        titleSmall = base.titleSmall.copy(fontWeight = FontWeight.SemiBold),
        bodyMedium = base.bodyMedium.copy(lineHeight = 21.sp),
        bodySmall = base.bodySmall.copy(lineHeight = 18.sp),
        labelSmall = base.labelSmall.copy(fontFamily = FontFamily.Monospace, letterSpacing = 0.3.sp),
    )
}

/** Soft, rounded corners throughout; cards and sheets read as one family. */
private val KairosShapes = Shapes(
    extraSmall = RoundedCornerShape(6.dp),
    small = RoundedCornerShape(10.dp),
    medium = RoundedCornerShape(14.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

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
