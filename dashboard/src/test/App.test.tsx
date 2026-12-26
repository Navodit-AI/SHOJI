import { render, screen } from "@testing-library/react";
import App from "../App";
import { STATS, PAGE, stubFetch } from "./fixtures";

afterEach(() => vi.unstubAllGlobals());

test("shows the demo banner when the server is in demo mode", async () => {
  stubFetch({
    "/api/config": { demo: true, default_model: "m", ml: true },
    "/api/stats": STATS,
    "/api/requests": PAGE,
  });
  render(<App />);
  expect(await screen.findByRole("note")).toHaveTextContent(
    "Never paste real personal data",
  );
});

test("no banner outside demo mode", async () => {
  stubFetch({
    "/api/config": { demo: false, default_model: null, ml: false },
    "/api/stats": STATS,
    "/api/requests": PAGE,
  });
  render(<App />);
  await screen.findAllByText(/./);
  expect(screen.queryByRole("note")).not.toBeInTheDocument();
});
