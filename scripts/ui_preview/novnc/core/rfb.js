// Preview-only stand-in for noVNC's RFB. Opens the real /desktop socket so the
// server's session and origin checks still apply, then draws a static sample
// desktop instead of decoding VNC (the preview server has no VNC backend).
export default class RFB extends EventTarget {
  constructor(target, url) {
    super();
    this._target = target; this._opened = false;
    this._socket = new WebSocket(url, ['binary']);
    this._socket.addEventListener('open', () => { this._opened = true; this._draw(); });
    this._socket.addEventListener('close', () => { if (!this._opened) this.dispatchEvent(new Event('disconnect')); });
  }
  _draw() {
    const canvas = document.createElement('canvas');
    canvas.width = 1280; canvas.height = 800;
    Object.assign(canvas.style, {width:'100%', height:'100%', objectFit:'contain', display:'block'});
    this._target.append(canvas);
    const image = new Image();
    const done = () => this.dispatchEvent(new Event('connect'));
    image.onload = () => { canvas.getContext('2d').drawImage(image, 0, 0, 1280, 800); done(); };
    image.onerror = done;
    image.src = '/novnc/desktop.png';
  }
  disconnect() { this._opened = false; try { this._socket.close(); } catch {} this.dispatchEvent(new Event('disconnect')); }
}
