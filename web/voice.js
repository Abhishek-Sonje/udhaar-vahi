import {Room, RoomEvent, Track} from "livekit-client";

export function createVoice({request, language, t, status, audio, button, label, mute, idleSeconds}) {
  let room = null;
  let busy = false;
  let idleTimer;
  const idle = "सुरू करण्यासाठी बटण दाबा.";
  const idleDisconnect = "उधारीचा हिशेब वापरला नाही, म्हणून आवाज सत्र बंद केले.";
  const disconnected = "आवाज सेवा तुटली. पुन्हा सुरू करा.";

  function display(active, message) {
    label.textContent = t(active ? "बोलणे थांबवा" : "बोलायला सुरू करा");
    status.textContent = t(message);
    if (!active) mute.hidden = true;
  }

  function showListening(activeRoom) {
    const connected = [...activeRoom.remoteParticipants.values()].some((participant) => participant.isAgent);
    const micOn = activeRoom.localParticipant.isMicrophoneEnabled;
    mute.hidden = false;
    mute.textContent = t(micOn ? "माईक बंद करा" : "माईक सुरू करा");
    display(true, !micOn ? "माईक बंद आहे." :
      connected ? "माईक सुरू आहे. तुमची नोंद सांगा." : "मराठी सहाय्यक जोडत आहोत…");
    if (!activeRoom.canPlaybackAudio) status.append(" ",enableSound(activeRoom));
  }

  function clearRoom(activeRoom, message) {
    if (room !== activeRoom) return false;
    clearTimeout(idleTimer);
    room = null;
    audio.replaceChildren();
    display(false, message);
    return true;
  }

  async function end(activeRoom, message) {
    if (clearRoom(activeRoom, message)) await activeRoom.disconnect().catch(() => {});
  }

  function resetIdle(activeRoom) {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => end(activeRoom, idleDisconnect), idleSeconds * 1000);
  }

  async function toggle() {
    if (busy) return;
    busy = true;
    button.disabled = true;
    try {
      if (room) {
        await end(room, idle);
        return;
      }
      display(false,"आवाज सेवा जोडत आहोत…");
      const next = new Room({publishDefaults:{stopMicTrackOnMute:true}});
      room = next;
      resetIdle(next);
      next.on(RoomEvent.TrackSubscribed, (track) => {
        if (room === next && track.kind === Track.Kind.Audio) audio.append(track.attach());
      });
      next.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((node) => node.remove()));
      const presenceChanged = (participant) => {
        if (room === next && participant.isAgent && !busy) showListening(next);
      };
      next.on(RoomEvent.ParticipantConnected,presenceChanged);
      next.on(RoomEvent.ParticipantDisconnected, (participant) => {
        if (participant.isAgent) void end(next, disconnected);
      });
      next.on(RoomEvent.DataReceived, (payload, participant, _kind, topic) => {
        if (room !== next || !participant?.isAgent || topic !== "ledger-session") return;
        const message = new TextDecoder().decode(payload);
        if (message === "activity") resetIdle(next);
        if (message === "idle") void end(next, idleDisconnect);
      });
      next.on(RoomEvent.AudioPlaybackStatusChanged, () => {
        if (room === next && !next.canPlaybackAudio) {
          status.replaceChildren(t("आवाज ऐकण्यासाठी") + " ", enableSound(next));
        }
      });
      next.on(RoomEvent.Disconnected, () => clearRoom(next, disconnected));
      const playback = next.startAudio().catch(() => {});
      const config = await request("/api/voice",{language});
      if (room !== next) return;
      await next.connect(config.serverUrl,config.token);
      if (room !== next) {
        await next.disconnect();
        return;
      }
      await playback;
      if (room !== next) return;
      await next.localParticipant.setMicrophoneEnabled(true);
      if (room === next) {
        showListening(next);
      } else {
        await next.disconnect();
      }
    } catch (error) {
      const failed = room;
      const permission = ["NotAllowedError","PermissionDeniedError"].includes(error.name);
      const message = [409,429,503].includes(error.status) ? error.message :
        permission ? "ब्राउझरमध्ये माईकची परवानगी द्या." : "आवाज सेवा जोडली नाही. पुन्हा प्रयत्न करा.";
      if (failed) await end(failed, message);
    } finally {
      busy = false;
      button.disabled = false;
    }
  }

  mute.onclick = async () => {
    const active = room;
    if (!active || mute.disabled) return;
    mute.disabled = true;
    try {
      await active.localParticipant.setMicrophoneEnabled(!active.localParticipant.isMicrophoneEnabled);
      if (room === active) showListening(active);
      else await active.disconnect();
    } catch {
      if (room === active) status.textContent = t("माईक बदलता आला नाही. पुन्हा प्रयत्न करा.");
    } finally {
      mute.disabled = false;
    }
  };

  function enableSound(activeRoom) {
    const play = document.createElement("button");
    play.textContent = t("आवाज सुरू करा");
    play.onclick = async () => {
      try {
        await activeRoom.startAudio();
      } catch {
        status.textContent = t("ब्राउझरमध्ये आवाजाची परवानगी तपासा.");
        return;
      }
      if (room === activeRoom) showListening(activeRoom);
    };
    return play;
  }

  button.onclick = toggle;
  button.disabled = false;
  display(false,idle);
  return {
    async announce(id) {
      const active = room;
      const agent = [...(active?.remoteParticipants.values() ?? [])].find((participant) => participant.isAgent);
      if (agent) await active.localParticipant.performRpc({
        destinationIdentity:agent.identity, method:"announce_receipt", payload:id, responseTimeout:4000
      });
    }
  };
}
