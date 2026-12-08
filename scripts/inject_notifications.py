#!/usr/bin/env python3
from pathlib import Path
import sys
import math
import wave
import struct

JS = r"""
<script>
(function () {
  if (window.__agendaNotificationsInstalled) return;
  window.__agendaNotificationsInstalled = true;

  const STORE_KEY = "__agenda_notification_ids_v1";
  const LocalNotifications = window.Capacitor && window.Capacitor.Plugins &&
    window.Capacitor.Plugins.LocalNotifications;

  function parseDate(value) {
    if (typeof value !== "string") return null;
    const s = value.trim();
    let m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{2}))?/);
    if (m) return new Date(Number(m[1]), Number(m[2])-1, Number(m[3]), Number(m[4] || 0), Number(m[5] || 0));
    m = s.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})$/);
    if (m) return new Date(Number(m[3]), Number(m[2])-1, Number(m[1]));
    return null;
  }

  function findField(obj, names) {
    if (!obj || typeof obj !== "object") return null;
    for (const key of Object.keys(obj)) {
      if (names.includes(key.toLowerCase().replace(/[-_]/g, "")) && obj[key] != null) return obj[key];
    }
    return null;
  }

  function collectAppointments(value, output, depth) {
    if (!value || typeof value !== "object" || depth > 8) return;
    if (Array.isArray(value)) {
      value.forEach(v => collectAppointments(v, output, depth + 1));
      return;
    }
    const rawDate = findField(value, [
      "data", "date", "dataevento", "datacompromisso", "dia",
      "startdate", "datetime", "datainicio"
    ]);
    const parsed = parseDate(rawDate);
    if (parsed) {
      const rawTime = findField(value, ["hora", "time", "horario", "starttime"]);
      if (typeof rawTime === "string") {
        const tm = rawTime.match(/(\d{1,2}):(\d{2})/);
        if (tm && !String(rawDate).includes("T")) parsed.setHours(Number(tm[1]), Number(tm[2]), 0, 0);
      }
      const title = findField(value, ["titulo", "title", "nome", "assunto", "descricao", "description"]);
      output.push({
        date: parsed,
        title: typeof title === "string" && title.trim() ? title.trim() : "Compromisso agendado",
        time: typeof rawTime === "string" ? rawTime : ""
      });
    }
    Object.keys(value).forEach(k => {
      if (k !== STORE_KEY) collectAppointments(value[k], output, depth + 1);
    });
  }

  function stableId(item) {
    const s = item.title + "|" + item.date.toISOString();
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
    return (h >>> 0) % 2000000000 + 1;
  }

  async function syncNotifications() {
    if (!LocalNotifications) return;
    try {
      let permission = await LocalNotifications.checkPermissions();
      if (permission.display !== "granted") permission = await LocalNotifications.requestPermissions();
      if (permission.display !== "granted") return;

      if (LocalNotifications.createChannel) {
        await LocalNotifications.createChannel({
          id: "agenda-lembretes-v2",
          name: "Lembretes da Agenda",
          description: "Avisos dos compromissos do dia seguinte",
          sound: "sininho.wav",
          importance: 5,
          visibility: 1
        });
      }

      const appointments = [];
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (key && key !== STORE_KEY) {
          try { collectAppointments(JSON.parse(localStorage.getItem(key)), appointments, 0); } catch (_) {}
        }
      }

      const now = new Date();
      const notifications = [];
      const seen = new Set();
      appointments.forEach(item => {
        const reminder = new Date(item.date.getFullYear(), item.date.getMonth(), item.date.getDate() - 1, 22, 0, 0, 0);
        const id = stableId(item);
        if (reminder > now && !seen.has(id)) {
          seen.add(id);
          const when = item.time ? " às " + item.time : "";
          notifications.push({
            id,
            title: "Lembrete para amanhã",
            body: item.title + when,
            schedule: { at: reminder, allowWhileIdle: true },
            channelId: "agenda-lembretes-v2",
            extra: { source: "agenda-da-lorena" }
          });
        }
      });

      let previous = [];
      try { previous = JSON.parse(localStorage.getItem(STORE_KEY) || "[]"); } catch (_) {}
      if (previous.length) {
        await LocalNotifications.cancel({ notifications: previous.map(id => ({ id })) });
      }
      if (notifications.length) await LocalNotifications.schedule({ notifications });
      localStorage.setItem(STORE_KEY, JSON.stringify(notifications.map(n => n.id)));
    } catch (error) {
      console.error("Falha ao programar lembretes:", error);
    }
  }

  let timer;
  function queueSync() {
    clearTimeout(timer);
    timer = setTimeout(syncNotifications, 700);
  }

  const originalSetItem = Storage.prototype.setItem;
  Storage.prototype.setItem = function (key, value) {
    originalSetItem.call(this, key, value);
    if (key !== STORE_KEY) queueSync();
  };
  const originalRemoveItem = Storage.prototype.removeItem;
  Storage.prototype.removeItem = function (key) {
    originalRemoveItem.call(this, key);
    if (key !== STORE_KEY) queueSync();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", queueSync, { once: true });
  } else {
    queueSync();
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") queueSync();
  });
})();
</script>
"""

def inject_html():
    path = Path("www/index.html")
    if not path.exists():
        raise SystemExit("www/index.html não encontrado")
    html = path.read_text(encoding="utf-8")
    if "__agendaNotificationsInstalled" not in html:
        if "</body>" in html:
            html = html.replace("</body>", JS + "\n</body>", 1)
        else:
            html += JS
        path.write_text(html, encoding="utf-8")

def patch_manifest():
    path = Path(sys.argv[2])
    xml = path.read_text(encoding="utf-8")
    permission = '    <uses-permission android:name="android.permission.SCHEDULE_EXACT_ALARM" />\n'
    if "android.permission.SCHEDULE_EXACT_ALARM" not in xml:
        xml = xml.replace("<manifest", "<manifest", 1)
        pos = xml.find(">", xml.find("<manifest"))
        xml = xml[:pos+1] + "\n" + permission + xml[pos+1:]
        path.write_text(xml, encoding="utf-8")

def create_bell(): 
    target = Path(sys.argv[2])
    target.mkdir(parents=True, exist_ok=True)
    path = target / "sininho.wav"
    rate = 44100
    duration = 1.05
    samples = []
    for i in range(int(rate * duration)):
        t = i / rate
        envelope = math.exp(-3.8 * t)
        tone = (math.sin(2 * math.pi * 1760 * t) +
                0.62 * math.sin(2 * math.pi * 2217 * t) +
                0.25 * math.sin(2 * math.pi * 2640 * t))
        value = int(15000 * envelope * tone / 1.87)
        samples.append(struct.pack("<h", max(-32767, min(32767, value))))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(samples))

if len(sys.argv) > 1 and sys.argv[1] == "--manifest":
    patch_manifest()
elif len(sys.argv) > 1 and sys.argv[1] == "--sound":
    create_bell()
else:
    inject_html()
