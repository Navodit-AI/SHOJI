import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Playground from "../components/Playground";
import { SAMPLES } from "../samples";
import { RESULT, stubFetch } from "./fixtures";

afterEach(() => vi.unstubAllGlobals());

test("shows the original with highlights next to what the LLM sees", async () => {
  const calls = stubFetch({ "/api/playground": RESULT });
  render(<Playground />);
  await userEvent.click(screen.getByRole("button", { name: "Redact" }));

  const original = await screen.findByTestId("original");
  const marks = original.querySelectorAll("mark");
  expect([...marks].map((m) => m.textContent)).toEqual(["Aarav DuttaPERSON", "+91 98765 43210PHONE"]);
  const redacted = screen.getByTestId("redacted");
  expect(redacted).toHaveTextContent("Call <PERSON_1> on <PHONE_1>.");
  expect(redacted.querySelectorAll(".placeholder")).toHaveLength(2);

  const table = screen.getByText("Detections").closest("section")!;
  expect(within(table).getByText("NER model")).toBeInTheDocument();
  expect(within(table).getByText("rule (phone_in)")).toBeInTheDocument();

  expect(JSON.parse(String(calls[0].init!.body))).toEqual({
    text: SAMPLES[0].text,
    call_llm: false,
    model: null,
  });
});

test("samples fill the text box", async () => {
  render(<Playground />);
  await userEvent.click(screen.getByRole("button", { name: SAMPLES[2].label }));
  expect(screen.getByLabelText("Text to redact")).toHaveValue(SAMPLES[2].text);
});

test("send to the LLM shows the raw and restored replies", async () => {
  const llm = { model: "m", raw: "Hi <PERSON_1>!", restored: "Hi Aarav Dutta!" };
  const calls = stubFetch({ "/api/playground": { ...RESULT, llm } });
  render(<Playground />);
  await userEvent.click(screen.getByLabelText("Send to the LLM"));
  await userEvent.type(screen.getByLabelText("Model"), "m");
  await userEvent.click(screen.getByRole("button", { name: "Redact" }));

  expect(await screen.findByTestId("raw")).toHaveTextContent("Hi <PERSON_1>!");
  expect(screen.getByTestId("restored")).toHaveTextContent("Hi Aarav Dutta!");
  expect(JSON.parse(String(calls[0].init!.body))).toMatchObject({ call_llm: true, model: "m" });
});

test("a provider failure still shows the redaction", async () => {
  stubFetch({
    "/api/playground": () =>
      new Response(JSON.stringify({ ...RESULT, llm: { error: "The provider returned HTTP 429." } }), {
        status: 502,
      }),
  });
  render(<Playground />);
  await userEvent.click(screen.getByLabelText("Send to the LLM"));
  await userEvent.click(screen.getByRole("button", { name: "Redact" }));
  expect(await screen.findByText("The provider returned HTTP 429.")).toBeInTheDocument();
  expect(screen.getByTestId("redacted")).toHaveTextContent("<PHONE_1>");
});

test("request errors are shown", async () => {
  stubFetch({
    "/api/playground": () =>
      new Response(JSON.stringify({ error: { message: "Text is longer than 5000 characters." } }), {
        status: 413,
      }),
  });
  render(<Playground />);
  await userEvent.click(screen.getByRole("button", { name: "Redact" }));
  expect(await screen.findByText("Text is longer than 5000 characters.")).toBeInTheDocument();
});

test("in the demo only samples can be sent to the LLM", async () => {
  const calls = stubFetch({ "/api/playground": RESULT });
  render(<Playground demo />);
  const box = screen.getByLabelText("Text to redact");
  const llm = screen.getByRole("checkbox", { name: "Send to the LLM" });
  expect(llm).toBeEnabled(); // the first sample is preloaded
  await userEvent.click(llm);
  expect(screen.queryByLabelText("Model")).not.toBeInTheDocument();

  await userEvent.clear(box);
  await userEvent.type(box, "My own text");
  expect(llm).toBeDisabled();
  expect(llm).not.toBeChecked();
  expect(screen.getByText(/only the samples go to the LLM/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Redact" }));
  expect(JSON.parse(String(calls[0].init!.body))).toEqual({
    text: "My own text",
    call_llm: false,
    model: null,
  });
});
