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
  const [expanded, setExpanded] = useState(false);
  const [cutOff, setCutOff] = useState(false);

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
    const measure = () => setCutOff(element.scrollHeight > element.clientHeight + 1);
    measure();
    if (typeof ResizeObserver === "undefined") return; // jsdom has none; tests set sizes instead
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text, expanded]);

  const name = `${expanded ? CLAMP_TEXT.less : CLAMP_TEXT.more} of the ${label.toLowerCase()}`;
  return (
    <>
      <p id={id} ref={ref} className={expanded ? "clamped" : "clamped clamped--collapsed"}>
        {text}
      </p>
      {cutOff && (
        <button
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
