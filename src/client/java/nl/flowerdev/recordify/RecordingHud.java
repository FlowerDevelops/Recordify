package nl.flowerdev.recordify;

import java.util.Locale;

import net.fabricmc.fabric.api.client.rendering.v1.hud.HudElement;

import net.minecraft.client.DeltaTracker;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;

/**
 * Minimal "REC" indicator so the user can tell at a glance whether a session is
 * being written. It only appears while recording.
 */
public final class RecordingHud implements HudElement {
	private static final int COLOR_RECORDING = 0xFFFF5555;
	private static final int COLOR_BACKGROUND = 0xA0000000;

	private final RecorderManager manager;

	public RecordingHud(RecorderManager manager) {
		this.manager = manager;
	}

	@Override
	public void extractRenderState(GuiGraphicsExtractor extractor, DeltaTracker deltaTracker) {
		if (!this.manager.isRecording()) {
			return;
		}
		Minecraft minecraft = Minecraft.getInstance();
		if (minecraft.player == null || minecraft.font == null) {
			return;
		}

		Font font = minecraft.font;
		long elapsedMillis = this.manager.getElapsedMillis();
		long seconds = elapsedMillis / 1000L;
		String clock = String.format(Locale.ROOT, "%02d:%02d", seconds / 60L, seconds % 60L);
		String text = "\u25CF REC " + clock + "  " + this.manager.getTicks() + " ticks";

		int width = font.width(text);
		int x = extractor.guiWidth() - width - 6;
		int y = 6;
		extractor.fill(x - 3, y - 2, x + width + 3, y + font.lineHeight + 2, COLOR_BACKGROUND);
		extractor.text(font, text, x, y, COLOR_RECORDING, true);
	}
}
