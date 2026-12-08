package nl.flowerdev.recordify.mixin;

import net.minecraft.client.multiplayer.MultiPlayerGameMode;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

import nl.flowerdev.recordify.RecorderManager;

/**
 * Captures the exact tick on which a vanilla attack is sent. Reading the attack
 * key in the per-tick sample would miss the difference between "held down" and
 * "actually swung", which is the single most important signal in the data.
 */
@Mixin(MultiPlayerGameMode.class)
public abstract class MultiPlayerGameModeMixin {
	@Inject(method = "attack", at = @At("HEAD"))
	private void humanRecorder$captureAttack(Player player, Entity target, CallbackInfo callbackInfo) {
		RecorderManager.get().onAttack(player, target);
	}
}
