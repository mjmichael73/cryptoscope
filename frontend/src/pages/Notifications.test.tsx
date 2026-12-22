import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Notifications from './Notifications';
import { client } from '../api/client';
import type { NotificationChannel, NotificationSettings } from '../types';

const settings: NotificationSettings = {
  tenant_id: 'tenant-1',
  quiet_hours_enabled: false,
  quiet_start_minute: 1320,
  quiet_end_minute: 420,
  timezone: 'UTC',
  digest_enabled: false,
  digest_hour: 8,
};

const channel: NotificationChannel = {
  id: 'ch-1',
  tenant_id: 'tenant-1',
  name: 'ops',
  kind: 'slack',
  config: {},
  enabled: false,
  secret_configured: true,
  created_at: null,
  updated_at: null,
};

beforeEach(() => {
  vi.spyOn(client, 'listNotificationChannels').mockResolvedValue([]);
  vi.spyOn(client, 'getNotificationSettings').mockResolvedValue(settings);
  vi.spyOn(client, 'listNotificationDeliveries').mockResolvedValue([]);
  vi.spyOn(client, 'listDeliveryAttempts').mockResolvedValue([]);
  vi.spyOn(client, 'listNotificationDigests').mockResolvedValue([]);
});

afterEach(() => vi.restoreAllMocks());

describe('Notifications', () => {
  it('renders channels, settings, deliveries and digests', async () => {
    vi.mocked(client.listNotificationChannels).mockResolvedValue([channel]);
    vi.mocked(client.listNotificationDeliveries).mockResolvedValue([
      {
        id: 'd-1',
        rule_id: 'r-1',
        trigger_id: 't-1',
        channel_id: null,
        status: 'sent',
        attempts: 1,
        last_error: 'boom',
        created_at: '',
        sent_at: null,
      },
    ]);
    vi.mocked(client.listNotificationDigests).mockResolvedValue([
      {
        id: 'g-1',
        channel_id: 'ch-1',
        digest_date: '2026-06-01',
        trigger_count: 2,
        status: 'sent',
        error: null,
        created_at: '',
        sent_at: null,
      },
    ]);

    render(<Notifications />);

    expect(await screen.findByText('ops')).toBeInTheDocument();
    expect(screen.getByText('secret: configured')).toBeInTheDocument();
    expect(screen.getByText('disabled')).toBeInTheDocument();
    expect(screen.getByLabelText('Timezone')).toHaveValue('UTC');
    expect(screen.getByText(/rule r-1 · attempts 1 · boom/)).toBeInTheDocument();
    expect(screen.getByText(/ch-1 · 2 triggers · 2026-06-01/)).toBeInTheDocument();
  });

  it('creates an email channel and reloads', async () => {
    const create = vi.spyOn(client, 'createNotificationChannel').mockResolvedValue(channel);
    const list = vi.mocked(client.listNotificationChannels);
    render(<Notifications />);
    await waitFor(() => expect(list).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText('Channel name'), { target: { value: 'alerts' } });
    fireEvent.change(screen.getByLabelText('Recipients'), {
      target: { value: 'a@example.com, b@example.com' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create channel' }));

    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create).toHaveBeenCalledWith({
      name: 'alerts',
      kind: 'email',
      config: { to: ['a@example.com', 'b@example.com'] },
      secret: null,
      enabled: true,
    });
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
  });

  it('shows the chat id and secret for telegram', async () => {
    const create = vi.spyOn(client, 'createNotificationChannel').mockResolvedValue(channel);
    render(<Notifications />);
    await screen.findByLabelText('Timezone');

    fireEvent.change(screen.getByLabelText('Channel kind'), { target: { value: 'telegram' } });
    fireEvent.change(screen.getByLabelText('Channel name'), { target: { value: 'tg' } });
    fireEvent.change(screen.getByLabelText('Chat id'), { target: { value: '42' } });
    fireEvent.change(screen.getByLabelText('Secret'), { target: { value: 'bot-token' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create channel' }));

    await waitFor(() => expect(create).toHaveBeenCalledWith({
      name: 'tg',
      kind: 'telegram',
      config: { chat_id: '42' },
      secret: 'bot-token',
      enabled: true,
    }));
  });

  it('shows the secret for discord', async () => {
    const create = vi.spyOn(client, 'createNotificationChannel').mockResolvedValue(channel);
    render(<Notifications />);
    await screen.findByLabelText('Timezone');

    fireEvent.change(screen.getByLabelText('Channel kind'), { target: { value: 'discord' } });
    fireEvent.change(screen.getByLabelText('Channel name'), { target: { value: 'disc' } });
    fireEvent.change(screen.getByLabelText('Secret'), {
      target: { value: 'https://discord.example/hook' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create channel' }));

    await waitFor(() => expect(create).toHaveBeenCalledWith({
      name: 'disc',
      kind: 'discord',
      config: {},
      secret: 'https://discord.example/hook',
      enabled: true,
    }));
  });

  it('deletes a channel and reloads', async () => {
    vi.mocked(client.listNotificationChannels).mockResolvedValue([channel]);
    const remove = vi.spyOn(client, 'deleteNotificationChannel').mockResolvedValue();
    render(<Notifications />);

    fireEvent.click(await screen.findByRole('button', { name: 'Delete channel ops' }));

    await waitFor(() => expect(remove).toHaveBeenCalledWith('ch-1'));
    await waitFor(() => expect(client.listNotificationChannels).toHaveBeenCalledTimes(2));
  });

  it('saves edited settings', async () => {
    const save = vi.spyOn(client, 'saveNotificationSettings').mockResolvedValue(settings);
    render(<Notifications />);

    fireEvent.change(await screen.findByLabelText('Timezone'), {
      target: { value: 'Europe/Berlin' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith({ ...settings, timezone: 'Europe/Berlin' }),
    );
  });

  it('shows an error when loading fails', async () => {
    vi.mocked(client.getNotificationSettings).mockRejectedValue(new Error('backend down'));

    render(<Notifications />);

    expect(await screen.findByText('backend down')).toBeInTheDocument();
  });

  it('shows an error when creating a channel fails', async () => {
    vi.spyOn(client, 'createNotificationChannel').mockRejectedValue(
      new Error('invalid channel'),
    );
    render(<Notifications />);
    await screen.findByLabelText('Timezone');

    fireEvent.change(screen.getByLabelText('Channel name'), { target: { value: 'x' } });
    fireEvent.change(screen.getByLabelText('Recipients'), { target: { value: 'a@b' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create channel' }));

    expect(await screen.findByText('invalid channel')).toBeInTheDocument();
  });
});
