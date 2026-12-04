import { useId, useLayoutEffect, useRef, useState } from "react";

export const CLAMP_TEXT = {
  more: "Show more",
  less: "Show less",
} as const;

type Props = {
  text: string;
  label: string; // the field's label, e.g. "Description": names the button "Show more of the description"
};

/**
 * Long text clamped to a few lines (the recipe is in JobDetails.css, on `clamped--collapsed`
 * only), with a "Show more" button that appears only when the text is actually cut off.
 * The full text is always in the page, so screen readers and in-page search reach all of
 * it: the clamp is visual only.
 */
export function ClampedText({ text, label }: Props) {
  const id = useId();
  const ref = useRef<HTMLParagraphElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [cutOff, setCutOff] = useState(false);
  // True while the text holds the focus its button had when the button went away (below).
  const [textHasFocus, setTextHasFocus] = useState(false);

  // New text (another job, or a refresh) starts collapsed and is measured again.
  const [measuredText, setMeasuredText] = useState(text);
  if (text !== measuredText) {
    setMeasuredText(text);
    setExpanded(false);
    setCutOff(false);
  }

  // Measure only while collapsed: that's when the clamp applies. Once expanded, the button
  // stays (as "Show less") so focus never lands on nothing.
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || expanded) return;
    const measure = () => {
      const cut = element.scrollHeight > element.clientHeight + 1;
      // "Show less" after the panel got wider: the text now fits, so the button is about to
      // go while it has focus. Hand focus to the text, so the next Tab continues from here
      // instead of from the top of the page.
      if (!cut && buttonRef.current !== null && document.activeElement === buttonRef.current) {
        setTextHasFocus(true);
      }
      setCutOff(cut);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return; // jsdom has none; tests set sizes instead
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text, expanded]);

  // Runs after the render that removed the button and made the text focusable.
  useLayoutEffect(() => {
    if (textHasFocus) ref.current?.focus();
  }, [textHasFocus]);

  const name = `${expanded ? CLAMP_TEXT.less : CLAMP_TEXT.more} of the ${label.toLowerCase()}`;
  return (
    <>
      <p
        id={id}
        ref={ref}
        className={expanded ? "clamped" : "clamped clamped--collapsed"}
        // Focusable only while it holds that focus (never in the Tab order); gone once focus moves on.
        tabIndex={textHasFocus ? -1 : undefined}
        onBlur={() => setTextHasFocus(false)}
      >
        {text}
      </p>
      {cutOff && (
        <button
          ref={buttonRef}
          type="button"
          className="clamped__toggle"
          aria-expanded={expanded}
          aria-controls={id}
          aria-label={name}
          onClick={() => setExpanded((open) => !open)}
        >
          {expanded ? CLAMP_TEXT.less : CLAMP_TEXT.more}
        </button>
      )}
    </>
  );
}
