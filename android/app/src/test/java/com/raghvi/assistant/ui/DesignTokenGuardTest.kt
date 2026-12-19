package com.raghvi.assistant.ui

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * Screens take type, spacing and corners from the design system (ui/theme), so the app stays
 * consistent. This fails when a screen sets its own font size, an off-grid spacing value or a
 * one-off corner radius.
 */
class DesignTokenGuardTest {
    private val uiRoot = File("src/main/java/com/raghvi/assistant/ui")

    private val rules = listOf(
        Regex("""fontSize\s*=""") to "set a font size; use a MaterialTheme.typography style",
        Regex("""\b(3|5|6|7|9|10|11|13|14|15|18|22|26|28|30)\.dp\b""") to "use an off-grid dp; use Spacing or Sizes",
        Regex("""RoundedCornerShape\(\d+\.dp\)""") to "use a one-off corner; use MaterialTheme.shapes"
    )

    @Test
    fun `screens use the design tokens`() {
        assertTrue("UI sources not found at ${uiRoot.absolutePath}", uiRoot.isDirectory)
        val problems = uiRoot.walkTopDown()
            .filter { it.isFile && it.extension == "kt" && it.parentFile.name != "theme" }
            .flatMap { file ->
                file.readLines().withIndex().flatMap { (index, line) ->
                    rules.filter { (pattern, _) -> pattern.containsMatchIn(line) }
                        .map { (_, why) -> "${file.relativeTo(uiRoot)}:${index + 1} ${why}: ${line.trim()}" }
                }
            }
            .toList()
        assertTrue("Design token violations:\n" + problems.joinToString("\n"), problems.isEmpty())
    }
}
