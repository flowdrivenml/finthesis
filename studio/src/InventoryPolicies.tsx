import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Copy,
  FilePlus2,
  RotateCcw,
  Save,
  Trash2,
  RefreshCw,
  AlertTriangle,
} from "lucide-react";
import { api, post, type Workspace } from "./api";
import { Confirm, Facts, useReview } from "./InventoryReview";
import { EXCHANGE_LABELS } from "./format";

type Navigate = Workspace["navigate"];
type Row = Record<string, string>;

type ManualRate = {
  rate: string;
  as_of: string;
  source: string;
};

type ConversionPolicy = {
  automatic: boolean;
  max_price_age_seconds: number | null;
  max_leg_skew_seconds: number | null;
  max_hops: 1 | 2;
  bridge_assets: string[];
  prefer_same_exchange: boolean;
  allow_cross_exchange: boolean;
  allow_mixed_exchanges: boolean;
  source_exchanges: string[];
  equivalent_currencies: string[];
  manual_rates: Record<string, ManualRate>;
  valuation: string;
};

export type RankingPolicyDoc = {
  version: 1 | 2;
  metric: "turnover_24h" | "volume";
  volume_unit?: "base_asset" | null;
  group_by?: "base_asset" | null;
  exchanges: string[];
  markets: string[];
  instruments: string[];
  max_age_seconds: number;
  max_window_skew_seconds: number;
  comparison_currency?: string;
  estimates: "exclude" | "allow";
  allow_partial_universe: boolean;
  manual_preferences: string[];
  conversion?: ConversionPolicy;
  conversion_rates?: Record<string, string>;
  conversion_as_of?: string | null;
  conversion_source?: string | null;
};

type Library = {
  names: string[];
  presets: string[];
  template: string;
  template_policy?: RankingPolicyDoc;
};

type StructuredResponse = {
  name: string;
  version: string;
  policy: RankingPolicyDoc;
  unknown_fields: string[];
  has_legacy_rates: boolean;
};

const ALL_EXCHANGES = ["binance", "bybit", "okx", "gateio", "bitget"];
const ALL_MARKETS = ["spot", "linear", "inverse"];

const DEFAULT_CONVERSION: ConversionPolicy = {
  automatic: true,
  max_price_age_seconds: 3600,
  max_leg_skew_seconds: 300,
  max_hops: 2,
  bridge_assets: [],
  prefer_same_exchange: true,
  allow_cross_exchange: false,
  allow_mixed_exchanges: false,
  source_exchanges: [...ALL_EXCHANGES],
  equivalent_currencies: [],
  manual_rates: {},
  valuation: "reference_price_turnover",
};

const DEFAULT_POLICY: RankingPolicyDoc = {
  version: 2,
  metric: "turnover_24h",
  exchanges: [...ALL_EXCHANGES],
  markets: [...ALL_MARKETS],
  instruments: [],
  max_age_seconds: 3600,
  max_window_skew_seconds: 300,
  comparison_currency: "USDT",
  estimates: "exclude",
  allow_partial_universe: false,
  manual_preferences: [],
  conversion: { ...DEFAULT_CONVERSION },
};

function parseList(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((v) => v.trim())
    .filter(Boolean);
}

function toggleItem(list: string[], value: string): string[] {
  return list.includes(value)
    ? list.filter((x) => x !== value)
    : [...list, value];
}

function cloneDoc(doc: RankingPolicyDoc): RankingPolicyDoc {
  return JSON.parse(JSON.stringify(doc)) as RankingPolicyDoc;
}

function validateClient(
  name: string,
  doc: RankingPolicyDoc,
): Record<string, string> {
  const errs: Record<string, string> = {};
  if (!/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$/.test(name.trim())) {
    errs.name =
      "Use letters, digits, underscores or hyphens (starting with a letter or digit).";
  }
  if (!doc.markets.length) {
    errs.markets = "Select at least one market category.";
  }
  if (
    !Number.isInteger(doc.max_age_seconds) ||
    doc.max_age_seconds < 1 ||
    doc.max_age_seconds > 604800
  ) {
    errs.max_age_seconds =
      "Enter a whole number between 1 and 604,800 seconds.";
  }
  if (
    !Number.isInteger(doc.max_window_skew_seconds) ||
    doc.max_window_skew_seconds < 0 ||
    doc.max_window_skew_seconds > 86400
  ) {
    errs.max_window_skew_seconds =
      "Enter a whole number between 0 and 86,400 seconds.";
  }
  if (doc.metric === "turnover_24h") {
    const cc = (doc.comparison_currency ?? "").trim();
    if (!/^[A-Z0-9]{1,32}$/.test(cc)) {
      errs.comparison_currency =
        "Use uppercase letters or digits (for example USDT or USD).";
    }
    const conv = doc.conversion;
    if (conv) {
      if (!conv.source_exchanges.length) {
        errs.source_exchanges =
          "Select at least one conversion source exchange.";
      }
      if (conv.equivalent_currencies.includes(cc)) {
        errs.equivalent_currencies = `Do not repeat the comparison currency (${cc}).`;
      }
      for (const [code, rate] of Object.entries(conv.manual_rates)) {
        if (!/^[A-Z0-9]{1,32}$/.test(code)) {
          errs[`manual_${code}`] = "Use uppercase currency code.";
        } else if (
          !rate.rate.trim() ||
          Number(rate.rate) <= 0 ||
          Number.isNaN(Number(rate.rate))
        ) {
          errs[`manual_${code}`] = "Rate must be a positive number.";
        } else if (!rate.as_of.trim()) {
          errs[`manual_${code}`] = "Provide an ISO timestamp with timezone.";
        } else if (!rate.source.trim()) {
          errs[`manual_${code}`] = "Provide a source description.";
        }
      }
    }
  }
  return errs;
}

function VisualEditor({
  initialName,
  initialVersion,
  initialDoc,
  unknownFields,
  hasLegacyRates,
  isNew,
  isPreset,
  defaultsDoc,
  navigate,
  onSaved,
  onDuplicate,
}: {
  initialName: string;
  initialVersion: string;
  initialDoc: RankingPolicyDoc;
  unknownFields: string[];
  hasLegacyRates: boolean;
  isNew: boolean;
  isPreset: boolean;
  defaultsDoc: RankingPolicyDoc;
  navigate: Navigate;
  onSaved: (name: string) => void;
  onDuplicate: (name: string, doc: RankingPolicyDoc) => void;
}) {
  const [name, setName] = useState(initialName);
  const [doc, setDoc] = useState<RankingPolicyDoc>(() => cloneDoc(initialDoc));
  const [instrumentsText, setInstrumentsText] = useState(
    initialDoc.instruments.join("\n"),
  );
  const [prefsText, setPrefsText] = useState(
    initialDoc.manual_preferences.join("\n"),
  );
  const [bridgeText, setBridgeText] = useState(
    (initialDoc.conversion?.bridge_assets ?? []).join(", "),
  );
  const [equivText, setEquivText] = useState(
    (initialDoc.conversion?.equivalent_currencies ?? []).join(", "),
  );
  const [newRateCode, setNewRateCode] = useState("");
  const [dirty, setDirty] = useState(isNew);
  const { step, close, review, busy, error } = useReview();

  const update = (patch: Partial<RankingPolicyDoc>) => {
    setDoc((prev) => ({ ...prev, ...patch }));
    setDirty(true);
  };

  const updateConv = (patch: Partial<ConversionPolicy>) => {
    setDoc((prev) => ({
      ...prev,
      conversion: {
        ...(prev.conversion ?? DEFAULT_CONVERSION),
        ...patch,
      },
    }));
    setDirty(true);
  };

  const isVolume = doc.metric === "volume";
  const conv = doc.conversion ?? DEFAULT_CONVERSION;
  const fieldErrors = validateClient(name, doc);
  const hasErrors = Object.keys(fieldErrors).length > 0;

  const renderAndReview = useMutation({
    mutationFn: async () => {
      const rendered = await post<{ text: string }>(
        "/inventory/policy/render",
        {
          name: isNew ? null : initialName,
          version: isNew ? "" : initialVersion,
          document: doc,
        },
      );
      return rendered.text;
    },
    onSuccess: (text) => {
      review(
        {
          name: name.trim(),
          version: isNew ? "" : initialVersion,
          text,
        },
        isNew ? "Create ranking rule" : "Save ranking rules",
      );
    },
  });

  if (step) {
    return (
      <Confirm
        step={step}
        back={close}
        done={(result) =>
          result.operation
            ? navigate("/markets?tab=rankings")
            : onSaved(name.trim())
        }
      />
    );
  }

  return (
    <div className="stack policy-editor">
      <div className="panel pad stack">
        <div className="between">
          <div>
            <h2>{isNew ? "New ranking rule" : initialName}</h2>
            <p className="muted">
              Configure how instruments are filtered, normalized and ordered.
              {isPreset && " Built-in preset."}
            </p>
          </div>
          <div className="row">
            {!isNew && (
              <button
                type="button"
                onClick={() => onDuplicate(name, doc)}
                title="Create a new editable copy of this ranking rule"
              >
                <Copy size={14} /> Duplicate
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                const reset = cloneDoc(defaultsDoc);
                setDoc(reset);
                setInstrumentsText(reset.instruments.join("\n"));
                setPrefsText(reset.manual_preferences.join("\n"));
                setBridgeText(
                  (reset.conversion?.bridge_assets ?? []).join(", "),
                );
                setEquivText(
                  (reset.conversion?.equivalent_currencies ?? []).join(", "),
                );
                setDirty(true);
              }}
              title="Reset form fields to defaults"
            >
              <RotateCcw size={14} /> Restore defaults
            </button>
          </div>
        </div>

        {unknownFields.length > 0 && (
          <div className="market-warning-bar" role="status">
            <AlertTriangle size={15} />
            <span>
              Preserving unsupported fields on save: {unknownFields.join(", ")}.
            </span>
          </div>
        )}

        {/* GENERAL */}
        <section className="policy-group">
          <h3>General</h3>
          <div className="policy-grid">
            <label>
              Ranking name
              <input
                value={name}
                disabled={!isNew}
                maxLength={160}
                placeholder="research_universe"
                onChange={(e) => {
                  setName(e.target.value);
                  setDirty(true);
                }}
              />
              {fieldErrors.name && (
                <span className="field-error">{fieldErrors.name}</span>
              )}
            </label>
            <label>
              Ranking metric
              <select
                value={doc.metric}
                onChange={(e) => {
                  const metric = e.target.value as "turnover_24h" | "volume";
                  if (metric === "volume") {
                    update({
                      metric,
                      volume_unit: "base_asset",
                      group_by: "base_asset",
                      manual_preferences: [],
                    });
                    setPrefsText("");
                  } else {
                    update({
                      metric,
                      volume_unit: null,
                      group_by: null,
                      comparison_currency: doc.comparison_currency || "USDT",
                      conversion: doc.conversion ?? { ...DEFAULT_CONVERSION },
                    });
                  }
                }}
              >
                <option value="turnover_24h">
                  24-hour turnover (monetary)
                </option>
                <option value="volume">
                  24-hour volume (grouped by base asset)
                </option>
              </select>
            </label>
          </div>
          {isVolume && (
            <p className="muted">
              Volume rankings group strictly by base asset. Comparison currency
              and conversion settings do not apply.
            </p>
          )}
        </section>

        {/* INSTRUMENT UNIVERSE */}
        <section className="policy-group">
          <h3>Instrument universe</h3>
          <fieldset className="policy-checks">
            <legend>Exchanges (leave all unchecked for any supported)</legend>
            <div className="row">
              {ALL_EXCHANGES.map((ex) => (
                <label key={ex} className="inventory-check">
                  <input
                    type="checkbox"
                    checked={doc.exchanges.includes(ex)}
                    onChange={() =>
                      update({ exchanges: toggleItem(doc.exchanges, ex) })
                    }
                  />
                  {EXCHANGE_LABELS[ex] ?? ex}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className="policy-checks">
            <legend>Market categories</legend>
            <div className="row">
              {ALL_MARKETS.map((mkt) => (
                <label key={mkt} className="inventory-check">
                  <input
                    type="checkbox"
                    checked={doc.markets.includes(mkt)}
                    onChange={() =>
                      update({ markets: toggleItem(doc.markets, mkt) })
                    }
                  />
                  {mkt.charAt(0).toUpperCase() + mkt.slice(1)}
                </label>
              ))}
            </div>
            {fieldErrors.markets && (
              <span className="field-error">{fieldErrors.markets}</span>
            )}
          </fieldset>
          <label>
            Instrument restrictions (optional, one reference per line)
            <textarea
              rows={3}
              placeholder="bybit.linear.BTCUSDT"
              value={instrumentsText}
              onChange={(e) => {
                setInstrumentsText(e.target.value);
                update({ instruments: parseList(e.target.value) });
              }}
            />
          </label>
        </section>

        {/* OBSERVATION QUALITY */}
        <section className="policy-group">
          <h3>Observation quality</h3>
          <div className="policy-grid">
            <label>
              Maximum observation age (seconds)
              <input
                type="number"
                min={1}
                max={604800}
                step={1}
                value={doc.max_age_seconds}
                onChange={(e) =>
                  update({ max_age_seconds: Number(e.target.value) })
                }
              />
              {fieldErrors.max_age_seconds && (
                <span className="field-error">
                  {fieldErrors.max_age_seconds}
                </span>
              )}
            </label>
            <label>
              Maximum time-window skew (seconds)
              <input
                type="number"
                min={0}
                max={86400}
                step={1}
                value={doc.max_window_skew_seconds}
                onChange={(e) =>
                  update({ max_window_skew_seconds: Number(e.target.value) })
                }
              />
              {fieldErrors.max_window_skew_seconds && (
                <span className="field-error">
                  {fieldErrors.max_window_skew_seconds}
                </span>
              )}
            </label>
            <label>
              Estimated value handling
              <select
                value={doc.estimates}
                onChange={(e) =>
                  update({
                    estimates: e.target.value as "exclude" | "allow",
                  })
                }
              >
                <option value="exclude">Exclude estimated values</option>
                <option value="allow">Allow estimated values</option>
              </select>
            </label>
          </div>
          <label className="inventory-check">
            <input
              type="checkbox"
              checked={doc.allow_partial_universe}
              onChange={(e) =>
                update({ allow_partial_universe: e.target.checked })
              }
            />
            Allow partial universe when some scopes or observations are missing
          </label>
        </section>

        {/* CURRENCY AND CONVERSION (turnover only) */}
        {!isVolume && (
          <section className="policy-group">
            <h3>Currency and conversion</h3>
            <div className="policy-grid">
              <label>
                Comparison currency
                <input
                  value={doc.comparison_currency ?? "USDT"}
                  maxLength={32}
                  onChange={(e) =>
                    update({
                      comparison_currency: e.target.value.toUpperCase(),
                    })
                  }
                />
                {fieldErrors.comparison_currency && (
                  <span className="field-error">
                    {fieldErrors.comparison_currency}
                  </span>
                )}
              </label>
              <label>
                Maximum bridge hops
                <select
                  value={conv.max_hops}
                  onChange={(e) =>
                    updateConv({
                      max_hops: Number(e.target.value) as 1 | 2,
                    })
                  }
                >
                  <option value={1}>1 (direct pair only)</option>
                  <option value={2}>2 (direct or one bridge asset)</option>
                </select>
              </label>
            </div>
            <div className="row">
              <label className="inventory-check">
                <input
                  type="checkbox"
                  checked={conv.automatic}
                  onChange={(e) => updateConv({ automatic: e.target.checked })}
                />
                Automatic conversion using stored spot prices
              </label>
              <label className="inventory-check">
                <input
                  type="checkbox"
                  checked={conv.allow_cross_exchange}
                  onChange={(e) =>
                    updateConv({ allow_cross_exchange: e.target.checked })
                  }
                />
                Allow cross-exchange conversion
              </label>
            </div>
            <div className="policy-grid">
              <label>
                Max price age (seconds, optional)
                <input
                  type="number"
                  min={1}
                  max={604800}
                  placeholder="Reuse observation age"
                  value={conv.max_price_age_seconds ?? ""}
                  onChange={(e) =>
                    updateConv({
                      max_price_age_seconds: e.target.value
                        ? Number(e.target.value)
                        : null,
                    })
                  }
                />
              </label>
              <label>
                Max leg skew (seconds, optional)
                <input
                  type="number"
                  min={0}
                  max={86400}
                  placeholder="Reuse window skew"
                  value={conv.max_leg_skew_seconds ?? ""}
                  onChange={(e) =>
                    updateConv({
                      max_leg_skew_seconds: e.target.value
                        ? Number(e.target.value)
                        : null,
                    })
                  }
                />
              </label>
              <label>
                Bridge assets (comma-separated)
                <input
                  placeholder="BTC, ETH"
                  value={bridgeText}
                  onChange={(e) => {
                    setBridgeText(e.target.value);
                    updateConv({
                      bridge_assets: parseList(e.target.value.toUpperCase()),
                    });
                  }}
                />
              </label>
              <label>
                Equivalent currencies (comma-separated)
                <input
                  placeholder="USD"
                  value={equivText}
                  onChange={(e) => {
                    setEquivText(e.target.value);
                    updateConv({
                      equivalent_currencies: parseList(
                        e.target.value.toUpperCase(),
                      ),
                    });
                  }}
                />
                {fieldErrors.equivalent_currencies && (
                  <span className="field-error">
                    {fieldErrors.equivalent_currencies}
                  </span>
                )}
              </label>
            </div>
            <fieldset className="policy-checks">
              <legend>Conversion source exchanges</legend>
              <div className="row">
                {ALL_EXCHANGES.map((ex) => (
                  <label key={ex} className="inventory-check">
                    <input
                      type="checkbox"
                      checked={conv.source_exchanges.includes(ex)}
                      onChange={() =>
                        updateConv({
                          source_exchanges: toggleItem(
                            conv.source_exchanges,
                            ex,
                          ),
                        })
                      }
                    />
                    {EXCHANGE_LABELS[ex] ?? ex}
                  </label>
                ))}
              </div>
              {fieldErrors.source_exchanges && (
                <span className="field-error">
                  {fieldErrors.source_exchanges}
                </span>
              )}
            </fieldset>

            <div className="stack">
              <div className="between">
                <h4>Manual conversion rates</h4>
                <div className="row">
                  <input
                    placeholder="EUR"
                    maxLength={32}
                    value={newRateCode}
                    style={{ width: 96 }}
                    onChange={(e) =>
                      setNewRateCode(e.target.value.toUpperCase())
                    }
                  />
                  <button
                    type="button"
                    disabled={
                      !/^[A-Z0-9]{1,32}$/.test(newRateCode) ||
                      newRateCode in conv.manual_rates
                    }
                    onClick={() => {
                      updateConv({
                        manual_rates: {
                          ...conv.manual_rates,
                          [newRateCode]: {
                            rate: "1.0",
                            as_of: new Date().toISOString(),
                            source: "manual override",
                          },
                        },
                      });
                      setNewRateCode("");
                    }}
                  >
                    Add rate
                  </button>
                </div>
              </div>
              {Object.entries(conv.manual_rates).map(([code, entry]) => (
                <div key={code} className="policy-rate-row">
                  <strong className="mono">{code}</strong>
                  <input
                    aria-label={`${code} rate`}
                    value={entry.rate}
                    placeholder="1.08"
                    onChange={(e) =>
                      updateConv({
                        manual_rates: {
                          ...conv.manual_rates,
                          [code]: { ...entry, rate: e.target.value },
                        },
                      })
                    }
                  />
                  <input
                    aria-label={`${code} timestamp`}
                    value={entry.as_of}
                    placeholder="2026-01-01T00:00:00Z"
                    onChange={(e) =>
                      updateConv({
                        manual_rates: {
                          ...conv.manual_rates,
                          [code]: { ...entry, as_of: e.target.value },
                        },
                      })
                    }
                  />
                  <input
                    aria-label={`${code} source`}
                    value={entry.source}
                    placeholder="source"
                    onChange={(e) =>
                      updateConv({
                        manual_rates: {
                          ...conv.manual_rates,
                          [code]: { ...entry, source: e.target.value },
                        },
                      })
                    }
                  />
                  <button
                    type="button"
                    aria-label={`Remove ${code} rate`}
                    onClick={() => {
                      const next = { ...conv.manual_rates };
                      delete next[code];
                      updateConv({ manual_rates: next });
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                  {fieldErrors[`manual_${code}`] && (
                    <span className="field-error">
                      {fieldErrors[`manual_${code}`]}
                    </span>
                  )}
                </div>
              ))}
            </div>

            {hasLegacyRates && (
              <div className="stack">
                <p className="muted">
                  Legacy version 1 conversion rates detected. Existing values
                  are preserved verbatim unless cleared.
                </p>
                <div className="policy-grid">
                  <label>
                    Conversion timestamp
                    <input
                      value={doc.conversion_as_of ?? ""}
                      onChange={(e) =>
                        update({ conversion_as_of: e.target.value || null })
                      }
                    />
                  </label>
                  <label>
                    Conversion source
                    <input
                      value={doc.conversion_source ?? ""}
                      onChange={(e) =>
                        update({ conversion_source: e.target.value || null })
                      }
                    />
                  </label>
                </div>
              </div>
            )}
          </section>
        )}

        {/* ADVANCED */}
        <details className="policy-group">
          <summary>Advanced</summary>
          <div className="stack">
            <div className="policy-grid">
              <label>
                Policy schema version
                <select
                  value={doc.version}
                  onChange={(e) =>
                    update({ version: Number(e.target.value) as 1 | 2 })
                  }
                >
                  <option value={2}>Version 2 (recommended)</option>
                  <option value={1}>Version 1 (legacy)</option>
                </select>
              </label>
            </div>
            {!isVolume && (
              <label>
                Manual instrument preferences (one reference per line)
                <textarea
                  rows={3}
                  placeholder="bybit.linear.BTCUSDT"
                  value={prefsText}
                  onChange={(e) => {
                    setPrefsText(e.target.value);
                    update({ manual_preferences: parseList(e.target.value) });
                  }}
                />
              </label>
            )}
          </div>
        </details>

        {(error || renderAndReview.error) && (
          <p role="alert">{(error ?? renderAndReview.error)?.message}</p>
        )}

        <div className="row">
          <button
            className="primary"
            disabled={
              busy ||
              renderAndReview.isPending ||
              hasErrors ||
              (!isNew && !dirty)
            }
            onClick={() => renderAndReview.mutate()}
          >
            <Save size={14} /> Save ranking rules
          </button>
          {!isNew && (
            <button
              type="button"
              disabled={busy || dirty}
              title={
                dirty
                  ? "Save your changes before recalculating"
                  : "Build a new ranking snapshot from stored observations"
              }
              onClick={() =>
                review(
                  {
                    action: "build",
                    name: initialName,
                    version: initialVersion,
                  },
                  "Recalculate ranking",
                )
              }
            >
              <RefreshCw size={14} /> Recalculate ranking
            </button>
          )}
          {isPreset && !isNew && (
            <button
              type="button"
              disabled={busy || dirty}
              title="Contact providers to update observations, then publish this preset"
              onClick={() =>
                review(
                  {
                    action: "update",
                    name: initialName,
                    version: initialVersion,
                  },
                  "Refresh market data & publish",
                )
              }
            >
              Refresh market data
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function RankingSettings({
  navigate,
  initialPolicy,
}: {
  navigate: Navigate;
  initialPolicy?: string;
}) {
  const client = useQueryClient();
  const [choice, setChoice] = useState<string | undefined>(initialPolicy);
  const [draftCopy, setDraftCopy] = useState<{
    name: string;
    doc: RankingPolicyDoc;
  } | null>(null);
  const [message, setMessage] = useState("");
  const library = useQuery({
    queryKey: ["policies"],
    queryFn: ({ signal }) => api<Library>("/inventory/policies", signal),
  });
  const names = library.data?.names ?? [];
  const presets = library.data?.presets ?? [];
  const selected =
    draftCopy !== null
      ? ""
      : (choice ??
        (initialPolicy && names.includes(initialPolicy)
          ? initialPolicy
          : names.includes("turnover")
            ? "turnover"
            : (names[0] ?? "")));

  const structured = useQuery({
    queryKey: ["policy-structured", selected],
    enabled: !!selected && draftCopy === null,
    queryFn: ({ signal }) =>
      api<StructuredResponse>(
        "/inventory/policy/structured?name=" + encodeURIComponent(selected),
        signal,
      ),
    refetchOnWindowFocus: false,
  });

  if (library.error) return <p role="alert">{library.error.message}</p>;
  if (!library.data) return <p role="status">Loading ranking rules…</p>;

  const defaultsDoc = library.data.template_policy ?? DEFAULT_POLICY;

  return (
    <div className="stack">
      <div className="between">
        <div className="row">
          <label className="row">
            Rule
            <select
              aria-label="Ranking rule"
              value={draftCopy ? "__copy__" : selected}
              onChange={(e) => {
                setDraftCopy(null);
                setChoice(e.target.value);
                setMessage("");
              }}
            >
              {draftCopy && (
                <option value="__copy__">New copy (unsaved)</option>
              )}
              <option value="">New ranking rule</option>
              {names.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            onClick={() => {
              setDraftCopy(null);
              setChoice("");
              setMessage("");
            }}
          >
            <FilePlus2 size={14} /> New rule
          </button>
        </div>
        <button type="button" onClick={() => navigate("/markets?tab=rankings")}>
          View rankings
        </button>
      </div>
      {message && <p role="status">{message}</p>}
      {draftCopy ? (
        <VisualEditor
          key={"copy:" + draftCopy.name}
          initialName={draftCopy.name}
          initialVersion=""
          initialDoc={draftCopy.doc}
          unknownFields={[]}
          hasLegacyRates={!!draftCopy.doc.conversion_rates}
          isNew={true}
          isPreset={false}
          defaultsDoc={defaultsDoc}
          navigate={navigate}
          onDuplicate={() => {}}
          onSaved={(savedName) => {
            setDraftCopy(null);
            setChoice(savedName);
            setMessage(`Saved ranking rules · ${savedName}`);
            void client.invalidateQueries({ queryKey: ["policies"] });
            void client.invalidateQueries({ queryKey: ["policy-structured"] });
          }}
        />
      ) : selected === "" ? (
        <VisualEditor
          key="new"
          initialName=""
          initialVersion=""
          initialDoc={defaultsDoc}
          unknownFields={[]}
          hasLegacyRates={false}
          isNew={true}
          isPreset={false}
          defaultsDoc={defaultsDoc}
          navigate={navigate}
          onDuplicate={() => {}}
          onSaved={(savedName) => {
            setChoice(savedName);
            setMessage(`Saved ranking rules · ${savedName}`);
            void client.invalidateQueries({ queryKey: ["policies"] });
            void client.invalidateQueries({ queryKey: ["policy-structured"] });
          }}
        />
      ) : structured.error ? (
        <p role="alert">{structured.error.message}</p>
      ) : structured.data ? (
        <VisualEditor
          key={structured.data.name + ":" + structured.data.version}
          initialName={structured.data.name}
          initialVersion={structured.data.version}
          initialDoc={structured.data.policy}
          unknownFields={structured.data.unknown_fields}
          hasLegacyRates={structured.data.has_legacy_rates}
          isNew={false}
          isPreset={presets.includes(structured.data.name)}
          defaultsDoc={defaultsDoc}
          navigate={navigate}
          onDuplicate={(baseName, currentDoc) => {
            setDraftCopy({
              name: baseName + "_copy",
              doc: cloneDoc(currentDoc),
            });
            setMessage("");
          }}
          onSaved={(savedName) => {
            setChoice(savedName);
            setMessage(`Saved ranking rules · ${savedName}`);
            void client.invalidateQueries({ queryKey: ["policies"] });
            void client.invalidateQueries({ queryKey: ["policy-structured"] });
          }}
        />
      ) : (
        <p role="status">Loading ranking rule…</p>
      )}
    </div>
  );
}

export function Policies({ navigate }: { navigate: Navigate }) {
  return <RankingSettings navigate={navigate} />;
}

export function Maintenance({
  snapshot,
  navigate,
}: {
  snapshot: string;
  navigate: Navigate;
}) {
  const [selector, select] = useState(snapshot);
  const [all, toggle] = useState(false);
  const { step, close, review, busy, error } = useReview();
  const header = useQuery({
    queryKey: ["inventory", "snapshot", snapshot],
    enabled: !!snapshot,
    queryFn: ({ signal }) =>
      api<Row>("/inventory/snapshot?snapshot=" + snapshot, signal),
  });
  if (step)
    return <Confirm step={step} back={close} done={() => navigate("/runs")} />;
  return (
    <details className="panel pad">
      <summary>Snapshot details and maintenance</summary>
      <div className="stack">
        {header.error && <p role="alert">{header.error.message}</p>}
        {header.data && (
          <Facts
            data={{
              policy: header.data.policy_name ?? "—",
              published: header.data.created_at ?? "—",
              universe: `${header.data.included_count ?? "0"} / ${header.data.universe_count ?? "0"}`,
              comparison_currency: header.data.comparison_currency || "Grouped",
              status: header.data.status ?? "—",
            }}
          />
        )}
        <p className="muted">
          Inspect dependencies before removing a historical snapshot. Referenced
          snapshots remain protected.
        </p>
        <div className="row">
          <label>
            Ranking name or snapshot
            <input
              value={selector}
              disabled={all}
              onChange={(e) => select(e.target.value)}
            />
          </label>
          <label className="inventory-check">
            <input
              type="checkbox"
              checked={all}
              onChange={(e) => toggle(e.target.checked)}
            />
            All snapshots
          </label>
          <button
            disabled={busy || (!all && !selector)}
            onClick={() =>
              review(
                {
                  action: "delete",
                  all_snapshots: all,
                  selector: all ? undefined : selector.trim(),
                },
                "Delete eligible snapshots",
              )
            }
          >
            <Trash2 size={14} />
            Preview deletion
          </button>
        </div>
        {error && <p role="alert">{error.message}</p>}
      </div>
    </details>
  );
}
