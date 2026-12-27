import { useState } from "react";
import { Dialog } from "./Dialog";
import { PageHeader } from "./PageHeader";
import { useHandlerName, useSignedIn } from "./session";
import { money, time } from "./api";
import {
  BY_NAME,
  fromInput,
  GROUPS,
  show,
  toInput,
  UNITS,
  type Setting,
} from "./settingsList";
import {
  applyTheme,
  savedTheme,
  THEME_LABELS,
  THEMES,
  type Theme,
} from "./theme";
import { useAction } from "./useAction";
import { usePolling } from "./usePolling";

export interface PlatformSettings {
  settings: Record<string, number>;
  changes: {
    id: number;
    name: string;
    old_value: number;
    new_value: number;
    changed_by: string;
    changed_at: string;
  }[];
  models: {
    model: string;
    efforts: string[];
    input_price: number;
    output_price: number;
  }[];
}

function ChangeDialog({
  setting,
  value,
  onClose,
}: Readonly<{ setting: Setting; value: number; onClose: () => void }>) {
  const [entered, setEntered] = useState(toInput(setting, value));
  const { act, problem, busy } = useAction();
  const next = fromInput(setting, entered);

  const change = () => {
    void act(`/api/settings/${setting.name}`, { value: next }, "PUT").then(
      (accepted) => {
        if (accepted) onClose();
      },
    );
  };

  return (
    <Dialog
      title={`Change the ${setting.label.toLowerCase()}`}
      confirm="Change it"
      busy={busy || entered === "" || next === value}
      onConfirm={change}
      onClose={onClose}
    >
      <p>{setting.help}</p>
      <label className="field">
        New value ({UNITS[setting.unit].name})
        <input
          type="number"
          min={0}
          step="any"
          required
          value={entered}
          onChange={(event) => {
            setEntered(event.target.value);
          }}
        />
      </label>
      <p className="muted">
        It is {show(setting, value)} now. The change applies to the whole team,
        with your name on it.
      </p>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </Dialog>
  );
}

function Appearance() {
  const [theme, setTheme] = useState<Theme>(savedTheme);
  return (
    <section className="panel">
      <h2>Appearance</h2>
      <p className="muted">For this browser only.</p>
      <fieldset className="choices">
        <legend className="visually-hidden">Appearance</legend>
        {THEMES.map((choice) => (
          <label key={choice}>
            <input
              type="radio"
              name="theme"
              checked={theme === choice}
              onChange={() => {
                applyTheme(choice);
                setTheme(choice);
              }}
            />{" "}
            {THEME_LABELS[choice]}
          </label>
        ))}
      </fieldset>
    </section>
  );
}

function Models({ models }: Readonly<{ models: PlatformSettings["models"] }>) {
  return (
    <section className="panel">
      <h2>Models the claim agent may use</h2>
      <p className="muted">
        Set by our IT team in the platform's files. Prices are in US dollars for
        a million tokens.
      </p>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Model</th>
              <th>Reasoning efforts</th>
              <th className="number">Input price</th>
              <th className="number">Output price</th>
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model.model}>
                <td className="mono">{model.model}</td>
                <td>{model.efforts.join(", ")}</td>
                <td className="number">{money(model.input_price)}</td>
                <td className="number">{money(model.output_price)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Changes({
  changes,
}: Readonly<{ changes: PlatformSettings["changes"] }>) {
  const nameOf = useHandlerName();
  return (
    <section className="panel">
      <h2>Changes</h2>
      {changes.length === 0 ? (
        <p className="muted">
          Nobody has changed a setting yet. Each change will show here with who
          made it and when.
        </p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Setting</th>
                <th className="number">From</th>
                <th className="number">To</th>
                <th>Changed by</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {changes.map((change) => {
                const setting = BY_NAME[change.name];
                if (!setting) return null;
                return (
                  <tr key={change.id}>
                    <td>{setting.label}</td>
                    <td className="number">
                      {show(setting, change.old_value)}
                    </td>
                    <td className="number">
                      {show(setting, change.new_value)}
                    </td>
                    <td>{nameOf(change.changed_by)}</td>
                    <td>{time(change.changed_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Loaded({ data }: Readonly<{ data: PlatformSettings }>) {
  const { handler } = useSignedIn();
  const [changing, setChanging] = useState<Setting>();
  const valueOf = (setting: Setting) => data.settings[setting.name] ?? 0;
  return (
    <>
      {!handler.can_approve_over_limit && (
        <p className="notice">
          You can see these settings but not change them. Only a senior handler
          can change a setting, so ask one if something needs to change.
        </p>
      )}
      {GROUPS.map((group) => (
        <section key={group.title} className="panel">
          <h2>{group.title}</h2>
          <p className="muted">{group.help}</p>
          <ul
            className={
              handler.can_approve_over_limit ? "settings" : "settings read-only"
            }
          >
            {group.settings.map((setting) => (
              <li key={setting.name}>
                <div>
                  <h3>{setting.label}</h3>
                  <p className="muted">{setting.help}</p>
                </div>
                <span className="number">
                  {show(setting, valueOf(setting))}
                </span>
                {handler.can_approve_over_limit && (
                  <button
                    type="button"
                    className="secondary"
                    aria-label={`Change the ${setting.label.toLowerCase()}`}
                    onClick={() => {
                      setChanging(setting);
                    }}
                  >
                    Change
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
      <Models models={data.models} />
      <Changes changes={data.changes} />
      {changing && (
        <ChangeDialog
          setting={changing}
          value={valueOf(changing)}
          onClose={() => {
            setChanging(undefined);
          }}
        />
      )}
    </>
  );
}

export function Settings() {
  const { data, error } = usePolling<PlatformSettings>("/api/settings");
  return (
    <>
      <PageHeader title="Settings">
        The limits our agents work to, and how this dashboard looks.
      </PageHeader>
      <Appearance />
      {data && <Loaded data={data} />}
      {!data && !error && <p className="panel muted">Loading the settings</p>}
      {!data && error && (
        <p className="panel error">
          Could not load the settings. This page tries again every few seconds.
        </p>
      )}
    </>
  );
}
