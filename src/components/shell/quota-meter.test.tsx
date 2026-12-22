// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { QuotaMeter } from "./QuotaMeter";

describe("QuotaMeter", () => {
  it("counts runs against the daily limit", () => {
    render(<QuotaMeter used={5} limit={20} live />);
    expect(screen.getByText("Runs today 5/20")).toBeInTheDocument();
    expect(screen.getByTestId("quota-fill")).toHaveStyle({ width: "25%" });
    expect(screen.queryByText("Live quota used up")).toBeNull();
  });

  it("says the live quota is used up at the limit", () => {
    render(<QuotaMeter used={20} limit={20} live={false} />);
    expect(screen.getByText("Live quota used up")).toBeInTheDocument();
    expect(screen.getByTestId("quota-fill")).toHaveStyle({ width: "100%" });
  });

  it("says used up when every model is down below the limit", () => {
    render(<QuotaMeter used={3} limit={20} live={false} />);
    expect(screen.getByText("Live quota used up")).toBeInTheDocument();
    expect(screen.getByTestId("quota-fill")).toHaveStyle({ width: "100%" });
  });
});
