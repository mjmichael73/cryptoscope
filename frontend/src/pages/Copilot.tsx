import { useEffect, useRef, useState } from "react";
import { client } from "../api/client";
import CopilotUsagePanel from "../components/CopilotUsagePanel";
import type { CopilotConversation, CopilotDraft, CopilotMessage } from "../types";

/**
 * Market copilot: tenant-scoped chat over the platform's read APIs. A turn is
 * planned, backed by one market-data tool, and answered from that tool's
 * result; the tool used is shown under the answer so a reader can audit where
 * the numbers came from. A draft tool only proposes a write: the card it
 * produces needs an explicit Confirm before anything changes.
 */
export default function Copilot() {
  const [conversations, setConversations] = useState<CopilotConversation[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [messages, setMessages] = useState<CopilotMessage[]>([]);
  const [drafts, setDrafts] = useState<Record<string, CopilotDraft>>({});
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [stage, setStage] = useState("");
  const [error, setError] = useState("");
  const [showUsage, setShowUsage] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);

  const loadConversations = async (preferId?: string) => {
    try {
      const list = await client.listCopilotConversations();
      setConversations(list);
      const next = preferId || selectedId || list[0]?.id || "";
      setSelectedId(next);
      return next;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load conversations");
      return "";
    }
  };

  const loadDrafts = async (conversationId: string) => {
    if (!conversationId) {
      setDrafts({});
      return;
    }
    try {
      const list = await client.listCopilotDrafts(conversationId);
      setDrafts(Object.fromEntries(list.map((item) => [item.id, item])));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load drafts");
    }
  };

  const loadMessages = async (conversationId: string) => {
    if (!conversationId) {
      setMessages([]);
      setDrafts({});
      return;
    }
    try {
      setMessages(await client.listCopilotMessages(conversationId));
      await loadDrafts(conversationId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load messages");
    }
  };

  useEffect(() => {
    void loadConversations().then((id) => loadMessages(id));
    // Only on mount: later loads are explicit user actions.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages.length, sending, stage]);

  const newConversation = async () => {
    setError("");
    try {
      const { id } = await client.createCopilotConversation("New chat");
      await loadConversations(id);
      setMessages([]);
      setDrafts({});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start a conversation");
    }
  };

  const selectConversation = async (id: string) => {
    setSelectedId(id);
    await loadMessages(id);
  };

  const send = async () => {
    const content = draft.trim();
    if (!content || sending) return;
    setSending(true);
    setStage("");
    setError("");
    setDraft("");
    try {
      let conversationId = selectedId;
      if (!conversationId) {
        conversationId = (await client.createCopilotConversation(content.slice(0, 60))).id;
        setSelectedId(conversationId);
        await loadConversations(conversationId);
      }
      setMessages((previous) => [
        ...previous,
        {
          id: `local-user-${Date.now()}`,
          role: "user",
          content,
          tool: null,
          created_at: new Date().toISOString(),
        },
      ]);
      await client.sendCopilotMessageStream(conversationId, content, (event) => {
        if (event.type === "status") {
          setStage(event.stage === "answering" ? "Writing answer…" : "Thinking…");
        } else if (event.type === "tool") {
          setStage(`Reading ${event.tool.tool}…`);
        } else if (event.type === "draft") {
          setDrafts((previous) => ({ ...previous, [event.draft.id]: event.draft }));
        } else if (event.type === "done") {
          setMessages((previous) => [...previous, event.message]);
          if (event.draft) {
            setDrafts((previous) => ({ ...previous, [event.draft!.id]: event.draft! }));
          }
          setStage("");
        } else if (event.type === "error") {
          setError(event.detail);
        }
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "The copilot could not answer");
    } finally {
      setSending(false);
      setStage("");
    }
  };

  const resolveDraft = async (draftId: string, action: "confirm" | "cancel") => {
    if (!selectedId) return;
    setError("");
    try {
      if (action === "confirm") {
        const result = await client.confirmCopilotDraft(selectedId, draftId);
        setDrafts((previous) => ({
          ...previous,
          [draftId]: { ...previous[draftId], status: result.status },
        }));
      } else {
        const cancelled = await client.cancelCopilotDraft(selectedId, draftId);
        setDrafts((previous) => ({ ...previous, [draftId]: cancelled }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not resolve the draft");
    }
  };

  return (
    <div className="flex h-[calc(100vh-8rem)] max-w-6xl gap-4">
      <aside className="hidden w-56 shrink-0 flex-col rounded-lg border border-gray-800 bg-gray-900 sm:flex">
        <div className="flex items-center justify-between border-b border-gray-800 p-3">
          <h2 className="text-sm font-medium text-gray-300">Conversations</h2>
          <button
            type="button"
            onClick={() => void newConversation()}
            className="rounded bg-violet-600 px-2 py-1 text-xs font-medium text-white hover:bg-violet-500"
          >
            New
          </button>
        </div>
        <ul className="flex-1 overflow-y-auto p-2">
          {conversations.length === 0 && (
            <li className="p-2 text-xs text-gray-500">No conversations yet.</li>
          )}
          {conversations.map((conversation) => (
            <li key={conversation.id}>
              <button
                type="button"
                onClick={() => void selectConversation(conversation.id)}
                className={`w-full truncate rounded px-2 py-1.5 text-left text-xs ${
                  conversation.id === selectedId
                    ? "bg-violet-600/20 text-violet-200"
                    : "text-gray-400 hover:bg-gray-800"
                }`}
              >
                {conversation.title || "Untitled chat"}
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col rounded-lg border border-gray-800 bg-gray-900">
        <div className="border-b border-gray-800 p-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-medium text-gray-300">Market copilot</h2>
              <p className="text-xs text-gray-500">
                Ask about candles, indicators, prints, depth, order flow, or the screener.
                Requested changes arrive as drafts you confirm.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowUsage(true)}
              className="shrink-0 rounded-lg border border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-200 hover:bg-gray-800"
            >
              Usage
            </button>
          </div>
        </div>

        {error && (
          <div className="m-3 rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
            {error}
          </div>
        )}

        <div className="flex-1 space-y-3 overflow-y-auto p-3">
          {messages.length === 0 && (
            <p className="text-xs text-gray-500">
              No messages yet. Try “What is the RSI on BTCUSDT 1h?” or “Show the
              liquidity depth for ETHUSDT”.
            </p>
          )}
          {messages.map((message) => {
            const messageDraft = message.tool?.draft_id
              ? drafts[message.tool.draft_id]
              : undefined;
            return (
              <div
                key={message.id}
                className={`max-w-[85%] rounded-lg p-3 text-sm ${
                  message.role === "user"
                    ? "ml-auto bg-violet-600/20 text-gray-200"
                    : "bg-gray-800 text-gray-300"
                }`}
              >
                <p className="whitespace-pre-wrap">{message.content}</p>
                {message.tool && (
                  <p className="mt-1 text-xs text-gray-500">
                    via {message.tool.tool}
                    {message.tool.path ? ` · ${message.tool.path}` : ""}
                  </p>
                )}
                {messageDraft && (
                  <div className="mt-2 rounded border border-amber-700/50 bg-amber-900/10 p-2 text-xs">
                    <p className="text-amber-200">{messageDraft.summary}</p>
                    {messageDraft.status === "pending" ? (
                      <div className="mt-2 flex gap-2">
                        <button
                          type="button"
                          onClick={() => void resolveDraft(messageDraft.id, "confirm")}
                          className="rounded bg-amber-600 px-2 py-1 font-medium text-white hover:bg-amber-500"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          onClick={() => void resolveDraft(messageDraft.id, "cancel")}
                          className="rounded border border-gray-600 px-2 py-1 text-gray-300 hover:bg-gray-700"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <p className="mt-1 text-gray-400">Draft {messageDraft.status}.</p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          {sending && (
            <p className="text-xs text-gray-500">{stage || "Thinking…"}</p>
          )}
          <div ref={endRef} />
        </div>

        <div className="flex gap-2 border-t border-gray-800 p-3">
          <input
            aria-label="Message"
            className="flex-1 rounded border border-gray-700 bg-gray-800 px-3 py-2 text-sm"
            placeholder="Ask about the market…"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send();
              }
            }}
          />
          <button
            type="button"
            onClick={() => void send()}
            disabled={sending || draft.trim() === ""}
            className="rounded bg-violet-600 px-4 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50"
          >
            Send
          </button>
        </div>
      </section>

      {showUsage && <CopilotUsagePanel onClose={() => setShowUsage(false)} />}
    </div>
  );
}
