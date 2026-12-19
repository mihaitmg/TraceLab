/**
 * The bits of one numeric local, under a width the user picks: two's complement for the
 * integer widths, sign / exponent / fraction for IEEE 754. The recording has no C types,
 * so the panel says so, and it warns when the recorded number cannot be the value at the
 * chosen width (out of range, fractional, beyond 2^53, rounded to float32).
 *
 * It sits inline under its row and covers nothing, so a press elsewhere (a step button, the
 * timeline) keeps it open; Escape, its close button or its value's toggle close it. A
 * note or menu opened after it takes Escape first.
 */
import { TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { useEscapeKey } from "../../components/useDismiss";
import { cn } from "../../lib/cn";
import { BIT_MODES, type BitMode, defaultBitMode, floatBits, intBits } from "./bitView";

export function BitInspector({ name, value, onClose }: { name: string; value: number; onClose: () => void }) {
  // Follows the value's shape until the user picks a width, then keeps the pick across steps.
  const [chosen, setChosen] = useState<BitMode | null>(null);
  const mode = chosen ?? defaultBitMode(value);
  useEscapeKey(true, onClose);
  return (
    <section aria-label={`Bits of ${name}`} className="flex flex-col gap-2 rounded-md border border-line bg-slate-950/60 p-2 font-mono text-[11px]">
      <header className="flex items-center gap-2">
        <span className="text-slate-400">
          Bits of <span className="text-sky-300">{name}</span>
        </span>
        <button
          type="button"
          aria-label={`Close bits of ${name}`}
          title="Close (Esc)"
          onClick={onClose}
          className="ml-auto cursor-pointer rounded p-0.5 text-slate-500 transition-colors hover:bg-slate-800 hover:text-slate-200"
        >
          <X className="size-3.5" />
        </button>
      </header>
      <div role="group" aria-label="Bit width" className="flex flex-wrap gap-1">
        {BIT_MODES.map((option) => {
          const label = modeLabel(option);
          const pressed = option.kind === mode.kind && option.bits === mode.bits;
          return (
            <button
              key={label}
              type="button"
              aria-pressed={pressed}
              onClick={() => {
                setChosen(option);
              }}
              className={cn(
                "cursor-pointer rounded border px-1.5 py-0.5 text-[10px] transition-colors",
                pressed ? "border-sky-500/60 bg-sky-950/60 text-sky-200" : "border-line text-slate-400 hover:bg-slate-800 hover:text-slate-200",
              )}
            >
              {label}
            </button>
          );
        })}
      </div>
      {mode.kind === "int" ? <IntView value={value} bits={mode.bits} /> : <FloatView value={value} bits={mode.bits} />}
      <p className="text-[10px] leading-snug text-slate-500">C types are not part of the recording: pick the width of the declaration.</p>
    </section>
  );
}

function modeLabel(mode: BitMode): string {
  return `${mode.kind}${String(mode.bits)}`;
}

function IntView({ value, bits }: { value: number; bits: 8 | 16 | 32 | 64 }) {
  const view = intBits(value, bits);
  const integral = Number.isInteger(value);
  return (
    <>
      <BitGrid bits={view.bits} tone={(_, bit) => (bit === "1" ? "text-emerald-300" : "text-slate-600")} />
      <Readouts
        rows={[
          ["hex", view.hex],
          ["signed", view.signed],
          ["unsigned", view.unsigned],
        ]}
      />
      {!integral && <Warning>Not an integer: these are the bits of its integer part.</Warning>}
      {integral && !view.fits && <Warning>Out of range for int{bits}: these are its low {bits} bits.</Warning>}
      {integral && !view.exact && <Warning>Beyond 2^53: the recorded number is a rounded double, so the low bits may differ.</Warning>}
    </>
  );
}

const FIELD_TONE = {
  sign: "bg-rose-950/60 text-rose-300",
  exponent: "bg-amber-950/50 text-amber-300",
  fraction: "bg-sky-950/50 text-sky-300",
} as const;

function FloatView({ value, bits }: { value: number; bits: 32 | 64 }) {
  const view = floatBits(value, bits);
  const exponentEnd = 1 + view.exponentBits.length;
  const field = (index: number) => (index === 0 ? FIELD_TONE.sign : index < exponentEnd ? FIELD_TONE.exponent : FIELD_TONE.fraction);
  return (
    <>
      <BitGrid bits={view.bits} tone={(index, bit) => cn(field(index), bit === "0" && "opacity-60")} />
      <p className="flex flex-wrap gap-x-2 text-[10px]">
        <span className="text-rose-300">sign</span>
        <span className="text-amber-300">exponent ({view.exponentBits.length})</span>
        <span className="text-sky-300">fraction ({view.fractionBits.length})</span>
      </p>
      <Readouts
        rows={[
          ["hex", view.hex],
          ["sign", view.sign === 1 ? "− (1)" : "+ (0)"],
          ["exponent", view.exponent === null ? "—" : `2^${String(view.exponent)}`],
          ["class", view.kind],
          ["stored", view.stored],
        ]}
      />
      {view.changedByRounding && <Warning>float{bits} cannot hold the recorded number exactly: it stores the nearest representable value, shown in the stored row above.</Warning>}
    </>
  );
}

/** Most significant bit first, a gap between nibbles and a wider one between bytes. */
function BitGrid({ bits, tone }: { bits: string; tone: (index: number, bit: string) => string }) {
  const bytes = chunks(bits, 8);
  return (
    <div className="flex flex-wrap gap-x-2 gap-y-1 leading-4" title="Most significant bit first">
      {bytes.map((byte, b) => (
        <span key={b} className="inline-flex gap-1">
          {chunks(byte, 4).map((nibble, n) => (
            <span key={n} className="inline-flex">
              {chunks(nibble, 1).map((bit, i) => (
                <span key={i} className={cn("w-[1.1ch] text-center", tone(b * 8 + n * 4 + i, bit))}>
                  {bit}
                </span>
              ))}
            </span>
          ))}
        </span>
      ))}
    </div>
  );
}

function Readouts({ rows }: { rows: readonly (readonly [string, string])[] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
      {rows.map(([label, text]) => (
        <div key={label} className="contents">
          <dt className="text-slate-500">{label}</dt>
          <dd className="max-h-24 overflow-y-auto break-all text-slate-200">{text}</dd>
        </div>
      ))}
    </dl>
  );
}

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-1 text-[10px] leading-snug text-amber-300">
      <TriangleAlert className="mt-px size-3 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

function chunks(text: string, size: number): string[] {
  const out: string[] = [];
  for (let i = 0; i < text.length; i += size) out.push(text.slice(i, i + size));
  return out;
}
