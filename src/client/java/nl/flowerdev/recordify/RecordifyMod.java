package nl.flowerdev.recordify;

import net.fabricmc.api.ClientModInitializer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Client-only entrypoint for the human input recorder. Nothing here modifies the
 * world, sends packets or touches combat values; it only reads local state.
 */
public final class RecordifyMod implements ClientModInitializer {
	public static final String MOD_ID = "recordify";
	public static final Logger LOGGER = LoggerFactory.getLogger(MOD_ID);

	@Override
	public void onInitializeClient() {
		RecorderManager.get().initialize();
	}
}
