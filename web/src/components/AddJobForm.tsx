import { useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent } from "react";

import type { ApiClient, Job, WorkArrangement } from "../api/client";
import {
  DETAIL_FIELDS, firstError, LIMITS, saveFailure, TEXT, validate,
  type Draft, type Errors, type Field, type SaveFailure,
} from "../addJob";
import { ARRANGEMENT_LABEL } from "../format";
import { ChevronIcon } from "./icons";
import "./AddJobForm.css";

type Props = {
  client: Pick<ApiClient, "addJob">;
  draft: Draft; // kept by App, so closing the form never loses what was typed
  onDraftChange: (draft: Draft) => void;
  onAdded: (job: Job) => void; // App closes the form, selects the job and focuses it
  onCancel: () => void;
  onShowExisting: (id: number) => void;
};

type InputOptions = {
  required?: boolean;
  type?: "text" | "url" | "email";
  inputMode?: "numeric";
  placeholder?: string;
  multiline?: boolean;
};

const hasDetails = (draft: Draft) => DETAIL_FIELDS.some((field) => draft[field] !== "");

export function AddJobForm({ client, draft, onDraftChange, onAdded, onCancel, onShowExisting }: Props) {
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<SaveFailure | null>(null);
  const [saving, setSaving] = useState(false); // drives the UI: Saving…, disabled buttons, aria-busy
  const savingRef = useRef(false); // the guard: set synchronously, so a second submit before the re-render is refused
  const [detailsOpen, setDetailsOpen] = useState(() => hasDetails(draft));
  const [focusRequest, setFocusRequest] = useState<{ target: Field | "save" } | null>(null);
  const fields = useRef(new Map<Field, HTMLElement>());
  const saveRef = useRef<HTMLButtonElement>(null);
  const id = useId();

  useEffect(() => {
    fields.current.get("company")?.focus();
  }, []);

  // After a render, so "More details" is already open when its field is focused.
  useEffect(() => {
    if (!focusRequest) return;
    (focusRequest.target === "save" ? saveRef.current : fields.current.get(focusRequest.target))?.focus();
  }, [focusRequest]);

  const register = (field: Field) => (el: HTMLElement | null) => {
    if (el) fields.current.set(field, el);
    else fields.current.delete(field);
  };

  function change(field: Field, value: string) {
    onDraftChange({ ...draft, [field]: value } as Draft);
    if (errors[field]) setErrors(({ [field]: _, ...rest }) => rest); // editing clears that field's message
    if (field === "url" && failure?.kind === "duplicate") setFailure(null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (savingRef.current) return;
    setFailure(null);
    const result = validate(draft);
    if (!result.ok) {
      setErrors(result.errors);
      const first = firstError(result.errors)!;
      if ((DETAIL_FIELDS as readonly Field[]).includes(first)) setDetailsOpen(true);
      setFocusRequest({ target: first });
      return;
    }
    setErrors({});
    savingRef.current = true;
    setSaving(true);
    let job: Job;
    try {
      job = await client.addJob(result.body); // only the request: a later error is never "Couldn't add"
    } catch (error) {
      const why = saveFailure(error);
      setFailure(why);
      savingRef.current = false;
      setSaving(false);
      setFocusRequest({ target: why.kind === "duplicate" ? "url" : "save" }); // never a disabled element
      return;
    }
    onAdded(job); // the role is saved; App closes the form (this component unmounts)
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Escape" && !saving) {
      event.preventDefault();
      onCancel();
    }
  }

  const duplicateOf = failure?.kind === "duplicate" ? failure.existingId : undefined;
  const duplicateId = `${id}-duplicate`;

  // A render helper, not a component: a component defined here would remount on every
  // keystroke and lose focus.
  function input(field: Exclude<Field, "work_arrangement">, label: string, options: InputOptions = {}) {
    const inputId = `${id}-${field}`;
    const errorId = `${inputId}-error`;
    const error = errors[field];
    const duplicate = field === "url" && duplicateOf !== undefined;
    const common = {
      id: inputId,
      ref: register(field),
      className: "field__input",
      value: draft[field],
      onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => change(field, e.target.value),
      maxLength: field in LIMITS ? LIMITS[field as keyof typeof LIMITS] : undefined,
      placeholder: options.placeholder,
      readOnly: saving, // read-only, not disabled, so a focused field keeps focus while saving
      "aria-required": options.required || undefined,
      "aria-invalid": error || duplicate ? true : undefined,
      "aria-describedby": [error && errorId, duplicate && duplicateId].filter(Boolean).join(" ") || undefined,
    };
    return (
      <div className="field">
        <label className="field__label" htmlFor={inputId}>
          {label}
          {options.required && <span className="field__required"> {TEXT.required}</span>}
        </label>
        {options.multiline ? (
          <textarea {...common} rows={3} />
        ) : (
          <input {...common} type={options.type ?? "text"} inputMode={options.inputMode} />
        )}
        {error && (
          <p id={errorId} className="field__error">
            {error}
          </p>
        )}
      </div>
    );
  }

  const arrangementId = `${id}-work_arrangement`;
  return (
    <aside className="panel add-form" aria-labelledby={`${id}-heading`}>
      <form className="add-form__form" noValidate onSubmit={submit} onKeyDown={onKeyDown} aria-busy={saving}>
        <h2 id={`${id}-heading`} className="panel__company">
          {TEXT.heading}
        </h2>
        {input("company", TEXT.company, { required: true })}
        {input("title", TEXT.title, { required: true })}
        {input("url", TEXT.url, { type: "url", placeholder: "https://" })}
        {duplicateOf !== undefined && (
          <div id={duplicateId} role="alert" className="add-form__alert">
            <p>{TEXT.duplicate}</p>
            {duplicateOf !== null && (
              <button type="button" className="button-secondary" onClick={() => onShowExisting(duplicateOf)}>
                {TEXT.showExisting}
              </button>
            )}
          </div>
        )}
        <details className="add-form__details" open={detailsOpen} onToggle={(e) => setDetailsOpen(e.currentTarget.open)}>
          <summary>
            <ChevronIcon />
            {TEXT.moreDetails}
          </summary>
          <div className="add-form__detail-fields">
            {input("location", TEXT.location)}
            <div className="field">
              <label className="field__label" htmlFor={arrangementId}>
                {TEXT.workArrangement}
              </label>
              <select
                id={arrangementId}
                ref={register("work_arrangement")}
                className="field__input"
                value={draft.work_arrangement}
                disabled={saving}
                onChange={(e) => change("work_arrangement", e.target.value)}
              >
                <option value="">{TEXT.notSpecified}</option>
                {(Object.keys(ARRANGEMENT_LABEL) as WorkArrangement[]).map((value) => (
                  <option key={value} value={value}>
                    {ARRANGEMENT_LABEL[value]}
                  </option>
                ))}
              </select>
            </div>
            <div className="add-form__pair">
              {input("salary_min", TEXT.salaryMin, { inputMode: "numeric", placeholder: "e.g. 55000" })}
              {input("salary_max", TEXT.salaryMax, { inputMode: "numeric", placeholder: "e.g. 65000" })}
            </div>
            {input("notes", TEXT.notes, { multiline: true })}
            {input("source", TEXT.source, { placeholder: "e.g. company site, referral" })}
            {input("contact_name", TEXT.contactName)}
            {input("contact_email", TEXT.contactEmail, { type: "email", placeholder: "name@example.com" })}
            {input("description", TEXT.description, { multiline: true })}
          </div>
        </details>
        {failure?.kind === "message" && (
          <p role="alert" className="add-form__alert">
            {failure.text}
          </p>
        )}
        <div className="add-form__actions">
          <button ref={saveRef} type="submit" className="button-primary" disabled={saving}>
            {saving ? TEXT.saving : TEXT.save}
          </button>
          <button type="button" className="button-secondary" onClick={onCancel} disabled={saving}>
            {TEXT.cancel}
          </button>
        </div>
      </form>
    </aside>
  );
}
