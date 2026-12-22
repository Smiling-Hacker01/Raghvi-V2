package com.raghvi.assistant.ui.privacy

import android.app.TimePickerDialog
import android.text.format.DateFormat
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import com.raghvi.assistant.network.BriefingPreferences
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing

/**
 * The daily briefing: whether it comes, and at what time of the user's morning.
 * [prefs] is null until the saved settings have loaded; the controls wait for them so a
 * change never overwrites the saved time with a default.
 */
@Composable
fun BriefingCard(
    prefs: BriefingPreferences?,
    onChange: (BriefingPreferences) -> Unit,
) {
    val context = LocalContext.current
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(Spacing.lg)) {
            Text("Daily Briefing", style = MaterialTheme.typography.titleMedium)
            Spacer(modifier = Modifier.height(Spacing.xs))
            Text(
                "Raghvi tells you what's on today — your calendar, today's tasks and " +
                    "anything pending — at the time you choose.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(modifier = Modifier.height(Spacing.md))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Morning briefing", modifier = Modifier.weight(1f))
                Switch(
                    checked = prefs?.opt_in ?: false,
                    enabled = prefs != null,
                    onCheckedChange = { checked -> prefs?.let { onChange(it.copy(opt_in = checked)) } }
                )
            }
            if (prefs?.opt_in == true) {
                Spacer(modifier = Modifier.height(Spacing.sm))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        "Time",
                        modifier = Modifier.weight(1f),
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    OutlinedButton(
                        onClick = {
                            val (hour, minute) = BriefingTime.parse(prefs.morning_time)
                            TimePickerDialog(
                                context,
                                { _, h, m -> onChange(prefs.copy(morning_time = BriefingTime.format(h, m))) },
                                hour,
                                minute,
                                DateFormat.is24HourFormat(context)
                            ).show()
                        }
                    ) {
                        Icon(
                            Icons.Default.Schedule,
                            contentDescription = null,
                            modifier = Modifier.padding(end = Spacing.xs).size(Sizes.iconSm)
                        )
                        Text(BriefingTime.label(prefs.morning_time))
                    }
                }
            }
        }
    }
}
