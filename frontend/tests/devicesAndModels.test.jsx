import React from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import DevicesPage from "../src/pages/DevicesPage";
import ModelsPage from "../src/pages/ModelsPage";
import Layout from "../src/components/Layout";
import { AuthProvider } from "../src/context/AuthContext";
import { setTokens } from "../src/services/tokenStore";

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Devices, Models & Responsive Layout", () => {
  it("lists devices, confirms before revoking, and sends X-Idempotency-Key", async () => {
    const user = userEvent.setup();
    setTokens("acc-1", "ref-1");

    let devices = [
      {
        id: "dev-uuid-1",
        device_name: "Alice Workstation",
        device_type: "desktop",
        os_info: "Windows 11",
        is_active: true,
        key_version: 2,
        master_key_version: "v1",
        registered_at: "2026-12-01T08:00:00Z",
        last_seen_at: "2026-12-15T11:30:00Z",
      },
    ];
    let revokeHeaderKey = null;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, opts) => {
        const u = String(url);
        if (u.includes("/api/v1/devices/?page=")) {
          return jsonResp({ count: devices.length, results: devices });
        }
        if (u.endsWith("/api/v1/devices/dev-uuid-1/revoke/")) {
          revokeHeaderKey = opts?.headers?.["X-Idempotency-Key"];
          devices = [{ ...devices[0], is_active: false }];
          return jsonResp(devices[0], 200);
        }
        return jsonResp({}, 404);
      })
    );

    render(
      <MemoryRouter>
        <DevicesPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("Alice Workstation")).toBeInTheDocument();
    expect(screen.getByText(/v2 \(v1\)/i)).toBeInTheDocument();

    // Clicking Revoke opens modal; cancelling leaves device active
    await user.click(screen.getByRole("button", { name: /^revoke$/i }));
    let dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /cancel/i }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(revokeHeaderKey).toBeNull();

    // Confirming revocation executes API call
    await user.click(screen.getByRole("button", { name: /^revoke$/i }));
    dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /revoke device/i }));

    expect(
      await screen.findByText(/revoked access for "Alice Workstation"/i)
    ).toBeInTheDocument();
    expect(revokeHeaderKey).toBeTruthy();
    expect(screen.getByText("Revoked")).toBeInTheDocument();
  });

  it("validates and activates model artifacts without exposing weights_path", async () => {
    const user = userEvent.setup();
    setTokens("acc-1", "ref-1");

    let artifacts = [
      {
        id: "art-1",
        pipeline_version: "v1-127d",
        feature_dimension: 127,
        n_samples: 40,
        n_classes: 2,
        knn_k: 5,
        confidence_threshold: 0.8,
        distance_threshold: 0.55,
        margin_threshold: 0.15,
        label_map: { Wave: 0, Pinch: 1 },
        weights_checksum: "99887766554433221100",
        trained_on_device_name: "Alice Workstation",
        validation_status: "PENDING",
        is_active: false,
        validation_error: "",
        created_at: "2026-12-15T10:00:00Z",
        activated_at: null,
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        const u = String(url);
        if (u.includes("/api/v1/model-artifacts/?page=")) {
          return jsonResp({ count: artifacts.length, results: artifacts });
        }
        if (u.endsWith("/api/v1/model-artifacts/art-1/validate/")) {
          artifacts = [{ ...artifacts[0], validation_status: "VALIDATED" }];
          return jsonResp(artifacts[0], 200);
        }
        if (u.endsWith("/api/v1/model-artifacts/art-1/activate/")) {
          artifacts = [
            { ...artifacts[0], is_active: true, activated_at: "2026-12-15T12:00:00Z" },
          ];
          return jsonResp(artifacts[0], 200);
        }
        return jsonResp({}, 404);
      })
    );

    const { container } = render(
      <MemoryRouter>
        <ModelsPage />
      </MemoryRouter>
    );

    expect((await screen.findAllByText(/Checking/i)).length).toBeGreaterThan(0);
    expect(container.textContent).not.toContain("weights_path");
    expect(container.textContent).not.toContain(".npz");

    await user.click(screen.getByRole("button", { name: /check model/i }));
    expect(await screen.findByText(/your model is ready to use!/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^activate$/i }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /activate model/i }));
    expect(await screen.findByText(/currently in use/i)).toBeInTheDocument();
  });

  it("toggles responsive mobile navigation menu cleanly", async () => {
    const user = userEvent.setup();
    render(
      <AuthProvider>
        <MemoryRouter>
          <Layout />
        </MemoryRouter>
      </AuthProvider>
    );

    const sidebar = screen.getByRole("complementary", { name: /primary navigation/i });
    const toggleBtn = screen.getByRole("button", { name: /toggle navigation menu/i });
    expect(sidebar).not.toHaveClass("open");

    await user.click(toggleBtn);
    expect(sidebar).toHaveClass("open");
    await user.click(toggleBtn);
    expect(sidebar).not.toHaveClass("open");
  });
});
