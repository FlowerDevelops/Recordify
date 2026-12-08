package nl.flowerdev.recordify;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.mojang.blaze3d.platform.InputConstants;

import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.keymapping.v1.KeyMappingHelper;
import net.fabricmc.fabric.api.client.networking.v1.ClientPlayConnectionEvents;
import net.fabricmc.fabric.api.client.rendering.v1.hud.HudElementRegistry;
import net.fabricmc.loader.api.FabricLoader;

import net.minecraft.ChatFormatting;
import net.minecraft.SharedConstants;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ServerData;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.player.Input;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;

import nl.flowerdev.recordify.RecordifyMod;

/**
 * Reads local client state once per tick and appends it to
 * {@code ticks.jsonl}. Attacks are captured by a mixin because a held attack
 * key and an actually executed swing are not the same event.
 *
 * <p>Everything here is observation only. No packets are sent, no gameplay
 * values are changed and nothing leaves the machine; the output is a plain text
 * folder the user can review and upload manually.</p>
 */
public final class RecorderManager {
	private static final int SCHEMA_VERSION = 1;
	private static final String RECORDER_VERSION = "1.0.0";
	private static final Gson GSON = new GsonBuilder()
		.disableHtmlEscaping()
		.create();
	private static final DateTimeFormatter SESSION_STAMP =
		DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss", Locale.ROOT);
	private static final int FLUSH_INTERVAL_TICKS = 20;

	private static final RecorderManager INSTANCE = new RecorderManager();

	private final Minecraft minecraft = Minecraft.getInstance();
	private final List<JsonObject> pendingAttacks = new ArrayList<>();

	private KeyMapping toggleKey;
	private boolean initialized;
	private boolean recording;

	private Path sessionDir;
	private BufferedWriter tickWriter;
	private String playerName = "player";
	private String playerUuid = "";
	private String serverLabel = "unknown";
	private long startedAtEpochMillis;
	private long startedAtNanos;
	private long lastSampleNanos;
	private int ticks;
	private int attacksThisTick;
	private float lastYaw;
	private float lastPitch;
	private boolean writeFailed;

	private RecorderManager() {
	}

	public static RecorderManager get() {
		return INSTANCE;
	}

	public void initialize() {
		if (this.initialized) {
			return;
		}
		this.initialized = true;

		KeyMapping.Category category = KeyMapping.Category.register(
			Identifier.fromNamespaceAndPath(RecordifyMod.MOD_ID, "recorder")
		);
		this.toggleKey = KeyMappingHelper.registerKeyMapping(new KeyMapping(
			"key.recordify.toggle",
			InputConstants.Type.KEYBOARD,
			InputConstants.KEY_F7,
			category
		));

		ClientTickEvents.END_CLIENT_TICK.register(this::onEndTick);

		HudElementRegistry.addLast(
			Identifier.fromNamespaceAndPath(RecordifyMod.MOD_ID, "recording"),
			new RecordingHud(this)
		);

		ClientPlayConnectionEvents.JOIN.register((handler, sender, client) -> {
			if (client.player != null) {
				client.player.sendSystemMessage(
					Component.literal("Recordify ready - press F7 to start or stop recording.")
						.withStyle(ChatFormatting.GRAY)
				);
			}
		});
		ClientPlayConnectionEvents.DISCONNECT.register((handler, client) -> stop("disconnect"));

		RecordifyMod.LOGGER.info(
			"Recordify ready. Sessions: {}",
			sessionsRoot()
		);
	}

	public boolean isRecording() {
		return this.recording;
	}

	public int getTicks() {
		return this.ticks;
	}

	public long getElapsedMillis() {
		if (!this.recording) {
			return 0L;
		}
		return (System.nanoTime() - this.startedAtNanos) / 1_000_000L;
	}

	public Path sessionDir() {
		return this.sessionDir;
	}

	private static Path sessionsRoot() {
		return FabricLoader.getInstance().getConfigDir()
			.resolve("recordify")
			.resolve("sessions");
	}

	private void onEndTick(Minecraft client) {
		if (this.toggleKey != null) {
			while (this.toggleKey.consumeClick()) {
				toggle(client);
			}
		}
		if (!this.recording) {
			return;
		}
		if (client.player == null || client.level == null) {
			stop("no-world");
			return;
		}
		try {
			sample(client);
		} catch (IOException exception) {
			this.writeFailed = true;
			stop("write-error");
			RecordifyMod.LOGGER.error("Could not write recorder sample", exception);
			chat(client, "Recorder stopped: could not write the session file.", ChatFormatting.RED);
		}
	}

	public void toggle(Minecraft client) {
		if (this.recording) {
			stop("manual");
		} else {
			start(client);
		}
	}

	public void start(Minecraft client) {
		if (this.recording) {
			return;
		}
		LocalPlayer player = client.player;
		if (player == null || client.level == null) {
			chat(client, "Join a world before starting the recorder.", ChatFormatting.RED);
			return;
		}

		this.playerName = sanitize(player.getGameProfile().name());
		this.playerUuid = player.getGameProfile().id() == null
			? ""
			: player.getGameProfile().id().toString();
		this.serverLabel = currentServerLabel(client);
		this.startedAtEpochMillis = System.currentTimeMillis();
		this.startedAtNanos = System.nanoTime();
		this.lastSampleNanos = this.startedAtNanos;
		this.lastYaw = player.getYRot();
		this.lastPitch = player.getXRot();
		this.ticks = 0;
		this.attacksThisTick = 0;
		this.writeFailed = false;
		this.pendingAttacks.clear();

		try {
			Path root = sessionsRoot();
			Files.createDirectories(root);
			String folderName = SESSION_STAMP.format(LocalDateTime.now())
				+ "-" + this.playerName;
			this.sessionDir = root.resolve(folderName);
			Files.createDirectories(this.sessionDir);
			this.tickWriter = Files.newBufferedWriter(
				this.sessionDir.resolve("ticks.jsonl"),
				StandardCharsets.UTF_8,
				StandardOpenOption.CREATE_NEW
			);
			this.recording = true;
			writeSession(false, "running");
			chat(client, "Recording started. Play legitimately; the session is saved to "
				+ this.sessionDir, ChatFormatting.GREEN);
			if (FabricLoader.getInstance().isModLoaded("script-pvp")) {
				chat(client, "Warning: Script PVP is loaded. Turn the practice bot OFF so the "
					+ "recording contains human input, not bot input.", ChatFormatting.YELLOW);
			}
			RecordifyMod.LOGGER.info("Recording human input to {}", this.sessionDir);
		} catch (IOException exception) {
			this.recording = false;
			closeQuietly();
			RecordifyMod.LOGGER.error("Could not start recorder session", exception);
			chat(client, "Could not start the recorder: " + exception.getMessage(), ChatFormatting.RED);
		}
	}

	public void stop(String reason) {
		if (!this.recording) {
			return;
		}
		this.recording = false;
		try {
			if (this.tickWriter != null) {
				this.tickWriter.flush();
			}
		} catch (IOException exception) {
			this.writeFailed = true;
			RecordifyMod.LOGGER.warn("Could not flush recorder", exception);
		}
		closeQuietly();
		if (this.sessionDir != null) {
			writeSession(true, reason);
			long seconds = getElapsedMillis() / 1000L;
			Minecraft client = Minecraft.getInstance();
			chat(client, "Recording stopped: " + this.ticks + " ticks, "
				+ seconds + "s. Files: " + this.sessionDir, ChatFormatting.GREEN);
			RecordifyMod.LOGGER.info("Stopped recording after {} ticks", this.ticks);
		}
	}

	private void closeQuietly() {
		if (this.tickWriter != null) {
			try {
				this.tickWriter.close();
			} catch (IOException exception) {
				RecordifyMod.LOGGER.warn("Could not close recorder writer", exception);
			}
			this.tickWriter = null;
		}
	}

	/**
	 * Called by the attack mixin before the vanilla swing is sent. Records the
	 * exact attack state rather than inferring it from the attack key.
	 */
	public void onAttack(Player attacker, Entity target) {
		if (!this.recording || attacker == null || target == null) {
			return;
		}
		if (Minecraft.getInstance().player != attacker) {
			return;
		}

		this.attacksThisTick++;
		JsonObject attack = new JsonObject();
		attack.addProperty("targetId", target.getId());
		attack.addProperty("targetType", EntityType.getKey(target.getType()).toString());
		if (target instanceof LivingEntity living) {
			attack.addProperty("targetName", living.getScoreboardName());
			attack.addProperty("targetHealth", round(living.getHealth(), 3));
			attack.addProperty("targetHurtTime", living.hurtTime);
			attack.addProperty("targetOnGround", target.onGround());
			attack.addProperty("targetSprinting", living.isSprinting());
		}
		attack.addProperty("charge", round(attacker.getAttackStrengthScale(0.5F), 4));
		attack.addProperty("sprinting", attacker.isSprinting());
		attack.addProperty("onGround", attacker.onGround());
		attack.addProperty("fallDistance", round(attacker.fallDistance, 4));
		attack.addProperty("inWater", attacker.isInWater());
		attack.addProperty("crit", isCritical(attacker));
		attack.addProperty("distance", round(eyeToHitbox(attacker.getEyePosition(), target.getBoundingBox()), 4));
		Vec3 look = attacker.getLookAngle();
		Vec3 aim = target instanceof LivingEntity living ? living.getEyePosition() : target.getBoundingBox().getCenter();
		Vec3 to = aim.subtract(attacker.getEyePosition());
		attack.addProperty("aimYawError", round(angleYaw(look, to), 4));
		attack.addProperty("aimPitchError", round(anglePitch(look, to), 4));
		this.pendingAttacks.add(attack);
	}

	private void sample(Minecraft client) throws IOException {
		LocalPlayer player = client.player;
		long now = System.nanoTime();
		double seconds = Math.max(1.0E-6, (now - this.lastSampleNanos) / 1_000_000_000.0);

		float yaw = player.getYRot();
		float pitch = player.getXRot();
		float deltaYaw = Mth.wrapDegrees(yaw - this.lastYaw);
		float deltaPitch = pitch - this.lastPitch;

		Vec3 velocity = player.getDeltaMovement();
		Vec3 position = player.position();

		JsonObject sample = new JsonObject();
		sample.addProperty("t", this.ticks);
		sample.addProperty("ms", (now - this.startedAtNanos) / 1_000_000L);
		sample.addProperty("yaw", round(yaw, 4));
		sample.addProperty("pitch", round(pitch, 4));
		sample.addProperty("dYaw", round(deltaYaw, 4));
		sample.addProperty("dPitch", round(deltaPitch, 4));
		sample.addProperty("yawSpeed", round(deltaYaw / seconds, 3));
		sample.addProperty("pitchSpeed", round(deltaPitch / seconds, 3));
		sample.addProperty("gui", client.gui != null && client.gui.screen() != null);

		Input keys = player.input == null ? Input.EMPTY : player.input.keyPresses;
		JsonObject keyObject = new JsonObject();
		keyObject.addProperty("f", keys.forward());
		keyObject.addProperty("b", keys.backward());
		keyObject.addProperty("l", keys.left());
		keyObject.addProperty("r", keys.right());
		keyObject.addProperty("jump", keys.jump());
		keyObject.addProperty("shift", keys.shift());
		keyObject.addProperty("sprint", keys.sprint());
		keyObject.addProperty("attack", client.options != null && client.options.keyAttack.isDown());
		keyObject.addProperty("use", client.options != null && client.options.keyUse.isDown());
		sample.add("keys", keyObject);

		JsonArray positionArray = new JsonArray();
		positionArray.add(round(position.x, 4));
		positionArray.add(round(position.y, 4));
		positionArray.add(round(position.z, 4));
		sample.add("pos", positionArray);

		JsonArray velocityArray = new JsonArray();
		velocityArray.add(round(velocity.x, 4));
		velocityArray.add(round(velocity.y, 4));
		velocityArray.add(round(velocity.z, 4));
		sample.add("vel", velocityArray);

		sample.addProperty("onGround", player.onGround());
		sample.addProperty("sprinting", player.isSprinting());
		sample.addProperty("shift", player.isShiftKeyDown());
		sample.addProperty("inWater", player.isInWater());
		sample.addProperty("hurtTime", player.hurtTime);
		sample.addProperty("health", round(player.getHealth(), 3));
		sample.addProperty("fallDistance", round(player.fallDistance, 4));
		sample.addProperty("charge", round(player.getAttackStrengthScale(0.5F), 4));
		sample.addProperty("usingItem", player.isUsingItem());

		addTarget(sample, client, player);

		if (!this.pendingAttacks.isEmpty()) {
			JsonArray attacks = new JsonArray();
			for (JsonObject attack : this.pendingAttacks) {
				attacks.add(attack);
			}
			sample.add("attacks", attacks);
			this.pendingAttacks.clear();
		}

		this.tickWriter.write(GSON.toJson(sample));
		this.tickWriter.newLine();
		if (this.ticks % FLUSH_INTERVAL_TICKS == 0) {
			this.tickWriter.flush();
		}

		this.lastYaw = yaw;
		this.lastPitch = pitch;
		this.lastSampleNanos = now;
		this.ticks++;
	}

	private void addTarget(JsonObject sample, Minecraft client, LocalPlayer player) {
		Entity crosshair = client.crosshairPickEntity;
		if (!(crosshair instanceof LivingEntity target)) {
			return;
		}

		Vec3 eye = player.getEyePosition();
		Vec3 look = player.getLookAngle();
		AABB box = target.getBoundingBox();
		Vec3 targetEye = target.getEyePosition();
		Vec3 center = box.getCenter();
		Vec3 toEye = targetEye.subtract(eye);
		Vec3 toCenter = center.subtract(eye);

		JsonObject targetObject = new JsonObject();
		targetObject.addProperty("id", target.getId());
		targetObject.addProperty("type", EntityType.getKey(target.getType()).toString());
		targetObject.addProperty("name", target.getScoreboardName());
		targetObject.addProperty("health", round(target.getHealth(), 3));
		targetObject.addProperty("hurtTime", target.hurtTime);
		targetObject.addProperty("onGround", target.onGround());
		targetObject.addProperty("sprinting", target.isSprinting());
		targetObject.addProperty("velY", round(target.getDeltaMovement().y, 4));
		targetObject.addProperty("distance", round(eye.distanceTo(targetEye), 4));
		targetObject.addProperty("hitboxDistance", round(eyeToHitbox(eye, box), 4));
		targetObject.addProperty("centerDistance", round(eye.distanceTo(center), 4));
		targetObject.addProperty("aimYawError", round(angleYaw(look, toEye), 4));
		targetObject.addProperty("aimPitchError", round(anglePitch(look, toEye), 4));
		targetObject.addProperty("centerYawError", round(angleYaw(look, toCenter), 4));
		targetObject.addProperty("centerPitchError", round(anglePitch(look, toCenter), 4));
		targetObject.addProperty("width", round(box.getXsize(), 4));
		targetObject.addProperty("height", round(box.getYsize(), 4));
		targetObject.addProperty("relX", round(target.getX() - player.getX(), 4));
		targetObject.addProperty("relY", round(target.getY() - player.getY(), 4));
		targetObject.addProperty("relZ", round(target.getZ() - player.getZ(), 4));
		sample.add("target", targetObject);
	}

	private void writeSession(boolean ended, String reason) {
		if (this.sessionDir == null) {
			return;
		}
		JsonObject session = new JsonObject();
		session.addProperty("schema", SCHEMA_VERSION);
		session.addProperty("recorderVersion", RECORDER_VERSION);
		session.addProperty("minecraft", SharedConstants.getCurrentVersion().name());
		session.addProperty("player", this.playerName);
		session.addProperty("uuid", this.playerUuid);
		session.addProperty("server", this.serverLabel);
		session.addProperty("startedAt", Instant.ofEpochMilli(this.startedAtEpochMillis).toString());
		session.addProperty("ticks", this.ticks);
		session.addProperty("durationMs", (System.nanoTime() - this.startedAtNanos) / 1_000_000L);
		if (ended) {
			session.addProperty("endedAt", Instant.now().toString());
			session.addProperty("stopReason", reason);
			session.addProperty("writeFailed", this.writeFailed);
		}
		session.addProperty("notes",
			"One JSON object per client tick in ticks.jsonl. Angles are degrees. "
				+ "dYaw/dPitch are per-tick deltas, yawSpeed/pitchSpeed are degrees per second. "
				+ "attacks are captured from MultiPlayerGameMode.attack. No chat or packets are recorded.");
		try {
			Files.writeString(
				this.sessionDir.resolve("session.json"),
				GSON.toJson(session),
				StandardCharsets.UTF_8
			);
		} catch (IOException exception) {
			RecordifyMod.LOGGER.warn("Could not write session metadata", exception);
		}
	}

	private static String currentServerLabel(Minecraft client) {
		ServerData server = client.getCurrentServer();
		if (server != null && server.ip != null && !server.ip.isBlank()) {
			return server.ip;
		}
		if (client.hasSingleplayerServer()) {
			return "singleplayer";
		}
		return "unknown";
	}

	private static boolean isCritical(Player player) {
		return player.fallDistance > 0.0F
			&& !player.onGround()
			&& !player.onClimbable()
			&& !player.isInWater()
			&& !player.isPassenger()
			&& !player.isSprinting()
			&& !player.hasEffect(net.minecraft.world.effect.MobEffects.BLINDNESS);
	}

	private static double eyeToHitbox(Vec3 eye, AABB box) {
		double x = Mth.clamp(eye.x, box.minX, box.maxX);
		double y = Mth.clamp(eye.y, box.minY, box.maxY);
		double z = Mth.clamp(eye.z, box.minZ, box.maxZ);
		return eye.distanceTo(new Vec3(x, y, z));
	}

	private static double angleYaw(Vec3 look, Vec3 to) {
		double current = Math.toDegrees(Math.atan2(-look.x, look.z));
		double wanted = Math.toDegrees(Math.atan2(-to.x, to.z));
		return Mth.wrapDegrees(wanted - current);
	}

	private static double anglePitch(Vec3 look, Vec3 to) {
		double lookLength = Math.max(1.0E-6, look.length());
		double toLength = Math.max(1.0E-6, to.length());
		double current = Math.toDegrees(Math.asin(Mth.clamp(look.y / lookLength, -1.0, 1.0)));
		double wanted = Math.toDegrees(Math.asin(Mth.clamp(to.y / toLength, -1.0, 1.0)));
		return wanted - current;
	}

	private static double round(double value, int decimals) {
		double factor = Math.pow(10.0, decimals);
		return Math.round(value * factor) / factor;
	}

	private static String sanitize(String value) {
		if (value == null || value.isBlank()) {
			return "player";
		}
		String cleaned = value.replaceAll("[^A-Za-z0-9_.-]", "_");
		return cleaned.isBlank() ? "player" : cleaned;
	}

	private static void chat(Minecraft client, String message, ChatFormatting color) {
		if (client != null && client.player != null) {
			client.player.sendSystemMessage(
				Component.literal(message).withStyle(color)
			);
		}
	}
}
