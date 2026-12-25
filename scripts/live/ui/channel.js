import { $, report, show } from "./ui.js";
const socket = new WebSocket("ws://" + location.host + "/ws");
socket.binaryType = "arraybuffer";
const queue = new Map();
let number = 0;
function send(data) {
  if (socket.readyState !== WebSocket.OPEN) return;
  socket.send(data instanceof ArrayBuffer ? data : JSON.stringify(data));
}
function rpc(type, args = {}) {
  return new Promise((resolve, reject) => {
    if (socket.readyState !== WebSocket.OPEN)
      return reject(new Error("Local server disconnected. Reload the page."));
    const request = ++number;
    queue.set(request, { resolve, reject });
    send({ ...args, type, request });
  });
}
function listen(media, eventReceived) {
  socket.onclose = (event) => {
    media.stop();
    for (const pending of queue.values())
      pending.reject(new Error("Disconnected from the interviewer."));
    queue.clear();
    $("host").className = "status";
    $("host").textContent = "Disconnected";
    $("start").disabled = true;
    show(
      "banner",
      event.code === 4001
        ? "The interviewer is open in another tab. Close that tab and reload."
        : "The local server disconnected. Capture stopped. Reload after restarting the launcher.",
    );
  };
  window.addEventListener("pagehide", () => {
    media.stop();
    socket.close();
  });
  socket.onmessage = ({ data }) => {
    if (data instanceof ArrayBuffer) {
      media.playGemini(data);
      return;
    }
    const msg = JSON.parse(data);
    if (msg.request && queue.has(msg.request)) {
      const pending = queue.get(msg.request);
      queue.delete(msg.request);
      if (msg.type === "error") pending.reject(new Error(msg.message));
      else pending.resolve(msg.result);
      return;
    }
    eventReceived(msg).catch(report);
  };
}
export { send, rpc, listen };
