import { type FormEvent, useEffect, useState } from "react";
import { client } from "../api/client";
import MarketDigestPanel from "../components/MarketDigestPanel";
import type {
  DeliveryAttempt,
  NotificationChannel,
  NotificationChannelKind,
  NotificationDelivery,
  NotificationDigest,
  NotificationSettings,
} from "../types";

const KINDS: NotificationChannelKind[] = ["email", "slack", "telegram", "webhook", "discord"];

export default function Notifications() {
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [settings, setSettings] = useState<NotificationSettings | null>(null);
  const [deliveries, setDeliveries] = useState<NotificationDelivery[]>([]);
  const [attempts, setAttempts] = useState<DeliveryAttempt[]>([]);
  void attempts;
  const [digests, setDigests] = useState<NotificationDigest[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState("");
  const [kind, setKind] = useState<NotificationChannelKind>("email");
  const [recipient, setRecipient] = useState("");
  const [chatId, setChatId] = useState("");
  const [secret, setSecret] = useState("");
  const [enabled, setEnabled] = useState(true);

  const reload = async () => {
    const [channelList, savedSettings, deliveryList, attemptList, digestList] = await Promise.all([
      client.listNotificationChannels(),
      client.getNotificationSettings(),
      client.listNotificationDeliveries(20),
      client.listDeliveryAttempts(20),
      client.listNotificationDigests(20),
    ]);
    setChannels(channelList);
    setSettings(savedSettings);
    setDeliveries(deliveryList);
    setAttempts(attemptList);
    setDigests(digestList);
  };

  useEffect(() => {
    void reload().catch((reason) =>
      setError(reason instanceof Error ? reason.message : "Could not load notifications"),
    );
  }, []);

  const submitChannel = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const config =
        kind === "email"
          ? { to: recipient.split(",").map((value) => value.trim()).filter(Boolean) }
          : kind === "telegram"
            ? { chat_id: chatId.trim() }
            : {};
      await client.createNotificationChannel({
        name,
        kind,
        config,
        secret: kind === "slack" || kind === "telegram" || kind === "webhook" || kind === "discord" ? secret || null : null,
        enabled,
      });
      setName("");
      setRecipient("");
      setChatId("");
      setSecret("");
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Channel could not be created");
    } finally {
      setBusy(false);
    }
  };

  const saveSettings = async (event: FormEvent) => {
    event.preventDefault();
    if (!settings) return;
    setBusy(true);
    setError(null);
    try {
      await client.saveNotificationSettings(settings);
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Settings could not be saved");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h2 className="text-xl font-bold">Notifications</h2>
        <p className="text-sm text-gray-500 mt-1">
          Notification channels, quiet hours, digests and delivery history
        </p>
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}

      <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 space-y-3">
        <h3 className="text-sm font-medium text-gray-200">Channels</h3>
        <form onSubmit={submitChannel} className="grid gap-3 sm:grid-cols-3">
          <input
            aria-label="Channel name"
            className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
            placeholder="Channel name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
          />
          <select
            aria-label="Channel kind"
            className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
            value={kind}
            onChange={(event) => setKind(event.target.value as NotificationChannelKind)}
          >
            {KINDS.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
          {kind === "email" && (
            <input
              aria-label="Recipients"
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              placeholder="ops@example.com, oncall@example.com"
              value={recipient}
              onChange={(event) => setRecipient(event.target.value)}
              required
            />
          )}
          {kind === "telegram" && (
            <input
              aria-label="Chat id"
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              placeholder="chat id"
              value={chatId}
              onChange={(event) => setChatId(event.target.value)}
              required
            />
          )}
          {(kind === "slack" || kind === "webhook" || kind === "telegram" || kind === "discord") && (
            <input
              aria-label="Secret"
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              placeholder="Webhook URL or bot token"
              value={secret}
              onChange={(event) => setSecret(event.target.value)}
            />
          )}
          <label className="flex items-center gap-2 text-xs text-gray-300">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
            />
            Enabled
          </label>
          <button
            type="submit"
            disabled={busy}
            className="rounded bg-violet-600 px-4 py-1.5 text-sm font-medium hover:bg-violet-500 disabled:opacity-50"
          >
            Create channel
          </button>
        </form>

        <ul className="mt-3 space-y-2 text-sm">
          {channels.map((channel) => (
            <li
              key={channel.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-gray-800 px-3 py-2"
            >
              <span>
                <span className="font-medium text-gray-100">{channel.name}</span>{" "}
                <span className="text-xs text-gray-500">{channel.kind}</span>
                {!channel.enabled && <span className="ml-2 text-xs text-amber-300">disabled</span>}
              </span>
              <span className="text-xs text-gray-500">
                secret: {channel.secret_configured ? "configured" : "none"}
              </span>
              <button
                type="button"
                aria-label={`Delete channel ${channel.name}`}
                className="rounded border border-rose-900 px-2 py-1 text-xs text-rose-300 hover:bg-rose-950/60"
                onClick={async () => {
                  await client.deleteNotificationChannel(channel.id);
                  await reload();
                }}
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      </section>

      {settings && (
        <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 space-y-3">
          <h3 className="text-sm font-medium text-gray-200">Quiet hours and digest</h3>
          <form onSubmit={saveSettings} className="grid gap-3 sm:grid-cols-3">
            <label className="flex items-center gap-2 text-xs text-gray-300">
              <input
                type="checkbox"
                checked={settings.quiet_hours_enabled}
                onChange={(event) =>
                  setSettings({ ...settings, quiet_hours_enabled: event.target.checked })
                }
              />
              Quiet hours
            </label>
            <input
              aria-label="Quiet start minute"
              type="number"
              min={0}
              max={1439}
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={settings.quiet_start_minute}
              onChange={(event) =>
                setSettings({ ...settings, quiet_start_minute: Number(event.target.value) })
              }
            />
            <input
              aria-label="Quiet end minute"
              type="number"
              min={0}
              max={1439}
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={settings.quiet_end_minute}
              onChange={(event) =>
                setSettings({ ...settings, quiet_end_minute: Number(event.target.value) })
              }
            />
            <input
              aria-label="Timezone"
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={settings.timezone}
              onChange={(event) =>
                setSettings({ ...settings, timezone: event.target.value })
              }
            />
            <label className="flex items-center gap-2 text-xs text-gray-300">
              <input
                type="checkbox"
                checked={settings.digest_enabled}
                onChange={(event) =>
                  setSettings({ ...settings, digest_enabled: event.target.checked })
                }
              />
              Daily digest
            </label>
            <input
              aria-label="Digest hour"
              type="number"
              min={0}
              max={23}
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={settings.digest_hour}
              onChange={(event) =>
                setSettings({ ...settings, digest_hour: Number(event.target.value) })
              }
            />
            <button
              type="submit"
              disabled={busy}
              className="rounded bg-violet-600 px-4 py-1.5 text-sm font-medium hover:bg-violet-500 disabled:opacity-50"
            >
              Save settings
            </button>
          </form>
        </section>
      )}

      <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 space-y-2">
        <h3 className="text-sm font-medium text-gray-200">Recent deliveries</h3>
        <ul className="text-xs text-gray-400 space-y-1">
          {deliveries.map((delivery) => (
            <li key={delivery.id}>
              {delivery.status} · rule {delivery.rule_id} · attempts {delivery.attempts}
              {delivery.last_error ? ` · ${delivery.last_error}` : ""}
            </li>
          ))}
        </ul>
      </section>

      <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 space-y-2">
        <h3 className="text-sm font-medium text-gray-200">Recent digests</h3>
        <ul className="text-xs text-gray-400 space-y-1">
          {digests.map((digest) => (
            <li key={digest.id}>
              {digest.status} · {digest.channel_id} · {digest.trigger_count} triggers · {digest.digest_date}
            </li>
          ))}
        </ul>
      </section>

      <MarketDigestPanel />
    </div>
  );
}
