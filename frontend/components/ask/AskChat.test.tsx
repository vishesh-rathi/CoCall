import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AskChat } from "@/components/ask/AskChat";
import { aFeed, onPage } from "@/test/meeting-feed";
import { fakeBackend } from "@/test/fake-backend";
import { clerk } from "@/test/fake-clerk";
import { router } from "@/test/fake-router";

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const PATH = `/api/meetings/${ID}/asks`;
const AT = "2026-11-21T10:42:00Z";

let nextId = 1;
const turn = (question: string, answer: string, found = true) => ({
  id: nextId++,
  question,
  answer,
  found,
  from_transcript: null,
  materials: null,
  citations: null,
  web_sources: null,
  asked_at: AT,
});

const kept = (...asks: ReturnType<typeof turn>[]) => ({
  status: 200,
  body: { asks },
});

function answeringEcho() {
  return (request: Request) =>
    request.json().then(({ question }: { question: string }) => ({
      status: 200,
      body: turn(question, `About ${question.toLowerCase()}`),
    }));
}

function renderChat() {
  render(onPage(<AskChat meetingId={ID} />));
  return userEvent.setup();
}

const composer = () => screen.getByLabelText(/your question/i);

function questionsShown() {
  const list = screen.getByRole("list", { name: /questions and answers/i });
  // Only the turns themselves: each answer has its own list of sources inside.
  return within(list)
    .getAllByRole("listitem")
    .filter((item) => item.parentElement === list)
    .map((item) => item.firstElementChild?.textContent);
}

describe("AskChat", () => {
  it("keeps the conversation on screen when reading it again fails", async () => {
    const asked = kept(turn("Seat price?", "₹1,200."));
    let reads = 0;
    fakeBackend({
      [`GET ${PATH}`]: () =>
        ++reads === 1 ? asked : { status: 503, body: { detail: "Restarting." } },
    });
    const feed = aFeed();
    render(onPage(<AskChat meetingId={ID} />, feed));
    await screen.findByText("₹1,200.");

    feed.outdate("materials");

    expect(await screen.findByText(/Restarting\./)).toBeInTheDocument();
    expect(screen.getByText("₹1,200.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows the conversation kept so far, oldest first", async () => {
    fakeBackend({
      [`GET ${PATH}`]: kept(turn("Seat price?", "₹1,200."), turn("Discount?", "Ten percent.")),
    });
    renderChat();

    expect(await screen.findByText("Ten percent.")).toBeInTheDocument();
    expect(questionsShown()).toEqual(["Seat price?", "Discount?"]);
  });

  it("copies an answer or a question when it's clicked", async () => {
    fakeBackend({
      [`GET ${PATH}`]: kept(turn("Seat price?", "₹1,200 a seat.")),
    });
    const user = renderChat();

    await user.click(await screen.findByText("₹1,200 a seat."));
    expect(await navigator.clipboard.readText()).toBe("₹1,200 a seat.");

    await user.click(screen.getByText("Seat price?"));
    expect(await navigator.clipboard.readText()).toBe("Seat price?");
  });

  it("asks follow-ups in order, keeping each under the last", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: kept(),
      [`POST ${PATH}`]: answeringEcho(),
    });
    const user = renderChat();
    await screen.findByText(/ask anything about this call/i);

    await user.type(composer(), "  Seat price?  {Enter}");
    expect(await screen.findByText("About seat price?")).toBeInTheDocument();
    expect(composer()).toHaveValue("");

    await user.type(composer(), "And with a discount?{Enter}");
    await screen.findByText("About and with a discount?");

    expect(questionsShown()).toEqual(["Seat price?", "And with a discount?"]);
    expect(requests.filter((r) => r.method === "POST").map((r) => r.body)).toEqual([
      { question: "Seat price?" },
      { question: "And with a discount?" },
    ]);
  });

  it("sends with Enter but makes a new line with Shift+Enter", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: kept(),
      [`POST ${PATH}`]: answeringEcho(),
    });
    const user = renderChat();
    await screen.findByText(/ask anything about this call/i);

    await user.type(composer(), "Line one{Shift>}{Enter}{/Shift}line two");
    expect(composer()).toHaveValue("Line one\nline two");
    expect(requests.some((r) => r.method === "POST")).toBe(false);

    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(requests.filter((r) => r.method === "POST").map((r) => r.body)).toEqual([
        { question: "Line one\nline two" },
      ]),
    );
    expect(questionsShown()).toEqual(["Line one\nline two"]);
  });

  it("asks a suggested question from an empty conversation", async () => {
    fakeBackend({ [`GET ${PATH}`]: kept(), [`POST ${PATH}`]: answeringEcho() });
    const user = renderChat();

    await user.click(await screen.findByRole("button", { name: "What are the next steps?" }));

    expect(await screen.findByText("About what are the next steps?")).toBeInTheDocument();
  });

  it("shows a question as thinking until answered, one at a time", async () => {
    let finish: () => void = () => undefined;
    fakeBackend({
      [`GET ${PATH}`]: kept(),
      [`POST ${PATH}`]: () =>
        new Promise((resolve) => {
          finish = () => resolve({ status: 200, body: turn("Q?", "A.") });
        }),
    });
    const user = renderChat();
    await screen.findByText(/ask anything about this call/i);

    await user.type(composer(), "Q?{Enter}");
    expect(await screen.findByText(/thinking/i)).toBeInTheDocument();

    await user.type(composer(), "Next?");
    expect(screen.getByRole("button", { name: /answering/i })).toBeDisabled();
    finish();

    expect(await screen.findByText("A.")).toBeInTheDocument();
    expect(screen.queryByText(/thinking/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  });

  it("renders an answer's Markdown as text, never as HTML", async () => {
    fakeBackend({
      [`GET ${PATH}`]: kept(
        turn("Prices?", "Two tiers:\n- **₹1,200** per seat\n- <img src=x onerror=alert(1)>"),
      ),
    });
    renderChat();

    expect(await screen.findByText("₹1,200")).toContainHTML("<strong");
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("marks an answer the call and Materials didn't hold", async () => {
    fakeBackend({
      [`GET ${PATH}`]: kept(turn("Budget?", "Nobody said.", false)),
    });
    renderChat();

    expect(await screen.findByText("Nobody said.")).toBeInTheDocument();
    expect(screen.getByText(/not in the call or materials/i)).toBeInTheDocument();
  });

  it("tags each cited Material, opening to its passages and the original at that page", async () => {
    const cited = {
      ...turn("Discount on page 412?", "Ten percent."),
      citations: [
        {
          material_id: "m-1",
          filename: "pricing.pdf",
          location: "page 412",
          passage: "Annual plans: 10% off.",
        },
        {
          material_id: "m-2",
          filename: "terms.docx",
          location: "",
          passage: "Whole terms.",
        },
      ],
    };
    fakeBackend({ [`GET ${PATH}`]: { status: 200, body: { asks: [cited] } } });
    const user = renderChat();

    const sources = await screen.findByRole("list", { name: "Sources" });
    expect(within(sources).getAllByRole("listitem")).toHaveLength(2);
    expect(sources).toHaveTextContent("pricing.pdf · page 412");
    expect(screen.queryByRole("list", { name: "Citations" })).toBeNull();

    await user.click(within(sources).getByRole("button", { name: /pricing\.pdf/ }));
    const citations = screen.getByRole("list", { name: "Citations" });
    expect(within(citations).getByText("Annual plans: 10% off.")).toBeVisible();
    expect(within(citations).getByRole("link", { name: /open page 412/i })).toHaveAttribute(
      "href",
      `/api/meetings/${ID}/materials/m-1/file#page=412`,
    );

    await user.click(within(sources).getByRole("button", { name: /terms\.docx/ }));
    expect(
      within(screen.getByRole("list", { name: "Citations" })).getByText("Whole terms."),
    ).toBeVisible();
    expect(screen.queryByText("Annual plans: 10% off.")).toBeNull();
  });

  it("refreshes a removed citation without losing a failed question or unsent draft", async () => {
    const old = turn("Price?", "Ten.");
    const citation = { material_id: "m-1", filename: "pricing.pdf", location: "", passage: "Ten." };
    let citations = [citation];
    fakeBackend({
      [`GET ${PATH}`]: () => ({ status: 200, body: { asks: [{ ...old, citations }] } }),
      [`POST ${PATH}`]: { status: 502, body: { detail: "Try again." } },
    });
    const user = userEvent.setup();
    const feed = aFeed();
    render(onPage(<AskChat meetingId={ID} />, feed));
    await screen.findByRole("button", { name: /pricing.pdf/i });
    await user.type(composer(), "Discount?{Enter}");
    await screen.findByRole("alert");
    await user.type(composer(), "Draft");

    citations = [];
    feed.outdate("materials");

    await waitFor(() => expect(screen.queryByRole("button", { name: /pricing.pdf/i })).toBeNull());
    expect(questionsShown()).toEqual(["Price?", "Discount?"]);
    expect(composer()).toHaveValue("Draft");
    expect(screen.getByRole("button", { name: /retry/i })).toBeEnabled();
  });

  it("links each web page an answer looked up, opening it in a new tab", async () => {
    const lookedUp = {
      ...turn("Repo rate?", "5.25 per cent, per rbi.org.in."),
      from_transcript: false,
      materials: [],
      citations: [],
      web_sources: [
        {
          title: "Monetary policy statement",
          url: "https://www.rbi.org.in/policy",
          site: "rbi.org.in",
          published: "05-Dec-2026",
        },
      ],
    };
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: { asks: [lookedUp] } },
    });
    renderChat();

    const sources = await screen.findByRole("list", { name: "Sources" });
    const page = within(sources).getByRole("link", {
      name: /rbi\.org\.in.*web page/i,
    });
    expect(page).toHaveAttribute("href", "https://www.rbi.org.in/policy");
    expect(page).toHaveAttribute("target", "_blank");
    expect(page).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(page).toHaveAttribute("title", expect.stringMatching(/05-Dec-2026.*check it/));
  });

  it("reminds that AI answers can be wrong beside the composer", async () => {
    fakeBackend({ [`GET ${PATH}`]: kept() });
    renderChat();

    expect(await screen.findByText("AI can be wrong. Check the sources.")).toBeVisible();
  });

  it("shows the keys to send in place of the reminder while a question is typed", async () => {
    fakeBackend({ [`GET ${PATH}`]: kept() });
    const user = renderChat();
    await screen.findByText("AI can be wrong. Check the sources.");

    await user.type(composer(), "Seat price?");
    expect(screen.getByText(/to send/)).toBeVisible();
    expect(screen.queryByText("AI can be wrong. Check the sources.")).toBeNull();

    await user.tab();
    expect(screen.getByText("AI can be wrong. Check the sources.")).toBeVisible();
    expect(screen.queryByText(/to send/)).toBeNull();
  });

  it("keeps a failed question in place to retry or remove", async () => {
    let fail = true;
    fakeBackend({
      [`GET ${PATH}`]: kept(),
      [`POST ${PATH}`]: () =>
        fail
          ? {
              status: 502,
              body: { detail: "CoCall couldn't answer just now; try again" },
            }
          : { status: 200, body: turn("Budget?", "Fifty lakh.") },
    });
    const user = renderChat();
    await screen.findByText(/ask anything about this call/i);

    await user.type(composer(), "Budget?{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't answer/i);
    expect(questionsShown()).toEqual(["Budget?"]);

    fail = false;
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Fifty lakh.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("removes a failed question when asked to", async () => {
    fakeBackend({
      [`GET ${PATH}`]: kept(),
      [`POST ${PATH}`]: { status: 502, body: { detail: "No" } },
    });
    const user = renderChat();
    await screen.findByText(/ask anything about this call/i);

    await user.type(composer(), "Budget?{Enter}");
    await user.click(await screen.findByRole("button", { name: /remove this question/i }));

    expect(await screen.findByText(/ask anything about this call/i)).toBeInTheDocument();
  });

  it("clears the conversation once confirmed", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: kept(turn("Seat price?", "₹1,200.")),
      [`DELETE ${PATH}`]: { status: 204 },
    });
    const user = renderChat();
    await screen.findByText("₹1,200.");

    await user.click(screen.getByRole("button", { name: /clear chat/i }));
    await user.click(await screen.findByRole("button", { name: /clear conversation/i }));

    expect(await screen.findByText(/ask anything about this call/i)).toBeInTheDocument();
    expect(screen.queryByText("₹1,200.")).not.toBeInTheDocument();
    expect(requests.some((r) => r.method === "DELETE")).toBe(true);
  });

  it("keeps the conversation if clearing it fails", async () => {
    fakeBackend({
      [`GET ${PATH}`]: kept(turn("Seat price?", "₹1,200.")),
      [`DELETE ${PATH}`]: {
        status: 500,
        body: { detail: "Database unavailable" },
      },
    });
    const user = renderChat();
    await screen.findByText("₹1,200.");

    await user.click(screen.getByRole("button", { name: /clear chat/i }));
    await user.click(await screen.findByRole("button", { name: /clear conversation/i }));

    expect(await screen.findByText(/database unavailable/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /cancel/i }));
    expect(screen.getByText("₹1,200.")).toBeInTheDocument();
  });

  it("can't clear an empty conversation", async () => {
    fakeBackend({ [`GET ${PATH}`]: kept() });
    renderChat();
    await screen.findByText(/ask anything about this call/i);

    expect(screen.getByRole("button", { name: /clear chat/i })).toBeDisabled();
  });

  it("offers to try again when the conversation couldn't load", async () => {
    let fail = true;
    fakeBackend({
      [`GET ${PATH}`]: () =>
        fail ? { status: 500, body: { detail: "Database unavailable" } } : kept(turn("Q?", "A.")),
    });
    const user = renderChat();

    expect(await screen.findByText(/couldn't load your conversation/i)).toBeInTheDocument();
    fail = false;
    await user.click(screen.getByRole("button", { name: /try again/i }));

    expect(await screen.findByText("A.")).toBeInTheDocument();
  });

  it("sends a signed-out person to sign in", async () => {
    fakeBackend({ [`GET ${PATH}`]: kept(), [`POST ${PATH}`]: { status: 401 } });
    const user = renderChat();
    await screen.findByText(/ask anything about this call/i);

    await user.type(composer(), "Budget?{Enter}");

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  });
});

it("blocks retry while another question is pending and keeps a newer server citation snapshot", async () => {
  const other = turn("Elsewhere?", "From another tab.");
  const saved = turn("Second?", "Latest answer.");
  const citation = { material_id: "m-1", filename: "gone.pdf", location: "", passage: "Old" };
  let finish = () => {};
  let requests = 0;
  let reads = 0;
  fakeBackend({
    [`GET ${PATH}`]: () => (++reads === 1 ? kept() : kept(other, saved)),
    [`POST ${PATH}`]: () => {
      if (++requests === 1) return { status: 502, body: { detail: "Try again." } };
      return new Promise((resolve) => {
        finish = () => resolve({ status: 200, body: { ...saved, citations: [citation] } });
      });
    },
  });
  const user = userEvent.setup();
  const feed = aFeed();
  render(onPage(<AskChat meetingId={ID} />, feed));
  await screen.findByText(/ask anything about this call/i);
  await user.type(composer(), "First?{Enter}");
  const retry = await screen.findByRole("button", { name: /retry/i });
  await user.type(composer(), "Second?{Enter}");
  await screen.findByText(/thinking/i);
  expect(retry).toBeDisabled();
  feed.outdate("materials");
  await waitFor(() => expect(reads).toBe(2));
  finish();
  await screen.findByText("Latest answer.");
  expect(screen.queryByRole("button", { name: /gone.pdf/i })).toBeNull();
  expect(retry).toBeEnabled();
  await screen.findByText("From another tab.");
  expect(screen.getAllByText("Latest answer.")).toHaveLength(1);
});

it("replaces cleared history and shows turns saved in another Panel after reconnect", async () => {
  const old = turn("Before?", "Old answer.");
  const recent = turn("After?", "New answer.");
  let server = kept(old);
  fakeBackend({ [`GET ${PATH}`]: () => server });
  const feed = aFeed();
  render(onPage(<AskChat meetingId={ID} />, feed));
  await screen.findByText("Old answer.");
  server = kept(recent);
  feed.outdate("materials");
  await screen.findByText("New answer.");
  expect(questionsShown()).toEqual(["After?"]);
});

it("doesn't send on the Enter that confirms an input method's word in Safari", async () => {
  const requests = fakeBackend({ [`GET ${PATH}`]: kept(), [`POST ${PATH}`]: answeringEcho() });
  renderChat();
  await screen.findByText(/ask anything about this call/i);
  fireEvent.change(composer(), { target: { value: "कीमत" } });

  fireEvent.keyDown(composer(), { key: "Enter", keyCode: 229 });

  expect(composer()).toHaveValue("कीमत");
  expect(requests.some((r) => r.method === "POST")).toBe(false);
});

describe("leaving before the answer is ready", () => {
  /** Asks, leaves while it's being answered; `finish` ends that request. */
  async function askAndLeave(reply: () => { status: number; body: unknown }) {
    let finish = () => {};
    fakeBackend({
      [`GET ${PATH}`]: kept(),
      [`POST ${PATH}`]: () => new Promise((resolve) => (finish = () => resolve(reply()))),
    });
    const { unmount } = render(onPage(<AskChat meetingId={ID} />));
    const user = userEvent.setup();
    await screen.findByText(/ask anything about this call/i);
    await user.type(composer(), "Price?{Enter}");
    await screen.findByText(/thinking/i);
    unmount();
    return () => act(async () => finish());
  }

  it("shows the question again on coming back, then its answer, once", async () => {
    const finish = await askAndLeave(() => ({ status: 200, body: turn("Price?", "₹1,200.") }));
    const { unmount } = render(onPage(<AskChat meetingId={ID} />));
    expect(await screen.findByText(/thinking/i)).toBeInTheDocument();
    expect(questionsShown()).toEqual(["Price?"]);

    await finish();

    expect(await screen.findByText("₹1,200.")).toBeInTheDocument();
    expect(questionsShown()).toEqual(["Price?"]);
    unmount();
    renderChat(); // The backend's list, empty here, is all that's shown from now on.
    expect(await screen.findByText(/ask anything about this call/i)).toBeInTheDocument();
  });

  it("offers to retry a question that failed meanwhile", async () => {
    const finish = await askAndLeave(() => ({ status: 502, body: { detail: "Try again." } }));
    await finish();

    renderChat();

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
    expect(screen.getByRole("button", { name: /retry/i })).toBeEnabled();
  });

  it("keeps it from the next person to sign in on the same tab", async () => {
    const finish = await askAndLeave(() => ({ status: 502, body: { detail: "Try again." } }));
    const asha = clerk.user;
    clerk.user = { ...asha, id: "user_ben" };
    try {
      renderChat();
      expect(await screen.findByText(/ask anything about this call/i)).toBeInTheDocument();
      expect(screen.queryByText("Price?")).toBeNull();
    } finally {
      clerk.user = asha;
    }
    await finish();
    cleanup();
    // Seen by its own asker, it isn't left for later tests.
    renderChat();
    await screen.findByRole("alert");
  });
});
