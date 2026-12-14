import {Room, RoomEvent, Track} from "livekit-client";

export function createVoice({request, language, t, status, audio, button, label}) {
  let room = null;
  let busy = false;
  let generation = 0;
  const idle = "सुरू करण्यासाठी बटण दाबा.";

  function display(active, message) {
    label.textContent = t(active ? "बोलणे थांबवा" : "बोलायला सुरू करा");
    status.textContent = t(message);
  }

  function showListening(activeRoom) {
    const connected = [...activeRoom.remoteParticipants.values()].some((participant) => participant.isAgent);
    display(true, connected ? "माईक सुरू आहे. तुमची नोंद सांगा." : "मराठी सहाय्यक जोडत आहोत…");
    if (!activeRoom.canPlaybackAudio) status.append(" ",enableSound(activeRoom));
  }

  async function toggle() {
    if (busy) return;
    const attempt = ++generation;
    busy = true;
    button.disabled = true;
    try {
      if (room) {
        const old = room;
        room = null;
        await old.disconnect();
        audio.replaceChildren();
        display(false,idle);
        return;
      }
      display(false,"आवाज सेवा जोडत आहोत…");
      const next = new Room();
      room = next;
      next.on(RoomEvent.TrackSubscribed, (track) => {
        if (generation === attempt && track.kind === Track.Kind.Audio) audio.append(track.attach());
      });
      next.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((node) => node.remove()));
      const presenceChanged = (participant) => {
        if (room === next && participant.isAgent && !busy) showListening(next);
      };
      next.on(RoomEvent.ParticipantConnected,presenceChanged);
      next.on(RoomEvent.ParticipantDisconnected,presenceChanged);
      next.on(RoomEvent.AudioPlaybackStatusChanged, () => {
        if (room === next && !next.canPlaybackAudio) {
          status.replaceChildren(t("आवाज ऐकण्यासाठी") + " ", enableSound(next));
        }
      });
      next.on(RoomEvent.Disconnected, () => {
        if (room !== next) return;
        room = null;
        audio.replaceChildren();
        display(false,"आवाज सेवा तुटली. पुन्हा सुरू करा.");
      });
      const playback = next.startAudio().catch(() => {});
      const config = await request("/api/voice",{language});
      await next.connect(config.serverUrl,config.token);
      await playback;
      await next.localParticipant.setMicrophoneEnabled(true);
      showListening(next);
    } catch (error) {
      const failed = room;
      room = null;
      await failed?.disconnect().catch(() => {});
      audio.replaceChildren();
      const permission = ["NotAllowedError","PermissionDeniedError"].includes(error.name);
      display(false, permission ? "ब्राउझरमध्ये माईकची परवानगी द्या." : "आवाज सेवा जोडली नाही. पुन्हा प्रयत्न करा.");
    } finally {
      busy = false;
      button.disabled = false;
    }
  }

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
