import React from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import GesturesPage from "../src/pages/GesturesPage";
import { setTokens } from "../src/services/tokenStore";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Gestures & Mappings Management Page", () => {
  it("lists, creates, inspects samples, handles mapping conflicts, and confirms delete", async () => {
    const user = userEvent.setup();
    setTokens("acc-1", "ref-1");

    let gestures = [
      {
        id: 10,
        uuid: "g-uuid-10",
        name: "Wave",
        description: "Wave hand",
        sample_count: 15,
        updated_at: "2026-12-10T10:00:00Z",
      },
    ];
    let mappings = [
      {
        id: 21,
        uuid: "m-uuid-21",
        gesture_id: 10,
        action_type: "keyboard_shortcut",
        action_param: "ctrl+c",
        is_active: true,
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, opts) => {
        const u = String(url);
        const method = opts?.method || "GET";

        if (u.includes("/api/v1/gestures/mappings/") && method === "GET") {
          return jsonResp({ count: mappings.length, results: mappings });
        }
        if (u.includes("/api/v1/gestures/?page=") && method === "GET") {
          return jsonResp({ count: gestures.length, results: gestures });
        }
        if (u.endsWith("/api/v1/gestures/") && method === "POST") {
          const payload = JSON.parse(opts.body);
          const created = {
            id: 11,
            uuid: "g-uuid-11",
            name: payload.name,
            description: payload.description || "",
            sample_count: 0,
            updated_at: "2026-12-15T12:00:00Z",
          };
          gestures = [...gestures, created];
          return jsonResp(created, 201);
        }
        if (u.includes("/api/v1/gestures/10/samples/") && method === "GET") {
          return jsonResp({
            count: 1,
            results: [
              {
                id: 99,
                uuid: "samp-uuid-123456",
                coordinate_space: "pixel_int_z_float",
                capture_width: 1280,
                capture_height: 720,
                created_at: "2026-12-15T11:00:00Z",
              },
            ],
          });
        }
        if (u.endsWith("/api/v1/gestures/mappings/") && method === "POST") {
          return jsonResp(
            {
              is_active: [
                "An active mapping already exists for this gesture. Deactivate it first.",
              ],
            },
            400
          );
        }
        if (u.endsWith("/api/v1/gestures/11/") && method === "DELETE") {
          gestures = gestures.filter((g) => g.id !== 11);
          return new Response(null, { status: 204 });
        }
        return jsonResp({ detail: "Unexpected" }, 404);
      })
    );

    render(
      <MemoryRouter>
        <GesturesPage />
      </MemoryRouter>
    );

    const gesturesSection = await screen.findByRole("region", {
      name: /registered gestures list/i,
    });
    expect(within(gesturesSection).getByText("Wave")).toBeInTheDocument();

    const mappingsSection = screen.getByRole("region", {
      name: /gesture-to-action mappings/i,
    });
    expect(within(mappingsSection).getByText("Keyboard Shortcut", { selector: "td" })).toBeInTheDocument();

    // Create new gesture
    await user.type(screen.getByLabelText(/gesture name/i), "Pinch");
    await user.click(screen.getByRole("button", { name: /add gesture/i }));
    expect(await screen.findByText(/created gesture "Pinch"/i)).toBeInTheDocument();
    expect(
      await within(gesturesSection).findByText("Pinch", { selector: "strong" })
    ).toBeInTheDocument();

    // Inspect samples on Wave
    const waveRow = within(gesturesSection).getByText("Wave").closest("tr");
    await user.click(within(waveRow).getByRole("button", { name: /inspect samples/i }));
    expect(await screen.findByText("1280 × 720")).toBeInTheDocument();
    expect(screen.getByText("pixel_int_z_float")).toBeInTheDocument();

    // Active mapping conflict surfaces backend error cleanly
    await user.click(screen.getByRole("button", { name: /create mapping/i }));
    expect(
      await screen.findByText(/an active mapping already exists for this gesture/i)
    ).toBeInTheDocument();

    // Delete requires confirmation
    const pinchRow = within(gesturesSection).getByText("Pinch", { selector: "strong" }).closest("tr");
    await user.click(within(pinchRow).getByRole("button", { name: /delete/i }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }));
    expect(await screen.findByText(/deleted gesture "Pinch"/i)).toBeInTheDocument();
  }, 15000);
});
