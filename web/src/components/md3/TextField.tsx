import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

function FieldWrap({ label, helperText, error, className = "", children }: {
  label?: string; helperText?: string; error?: boolean; className?: string; children: ReactNode;
}) {
  return (
    <div className={`flex flex-col gap-1 ${className}`}>
      {label && <label className="text-xs font-medium text-[var(--md-sys-color-on-surface-variant)] px-1">{label}</label>}
      {children}
      {helperText && <span className={`text-xs px-1 ${error ? "text-[var(--md-sys-color-error)]" : "text-[var(--md-sys-color-on-surface-variant)]"}`}>{helperText}</span>}
    </div>
  );
}

const borderCls = (error?: boolean) => error ? "border-[var(--md-sys-color-error)]" : "border-[var(--md-sys-color-outline)]";

export interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string; helperText?: string; error?: boolean; leading?: ReactNode; trailing?: ReactNode;
}
export function TextField({ label, helperText, error, leading, trailing, className, ...rest }: TextFieldProps) {
  return (
    <FieldWrap label={label} helperText={helperText} error={error} className={className}>
      <div className={`flex items-center gap-2 rounded-[12px] border px-3 h-11 bg-[var(--md-sys-color-surface)] transition-colors focus-within:border-[var(--md-sys-color-primary)] focus-within:ring-1 focus-within:ring-[var(--md-sys-color-primary)] ${borderCls(error)}`}>
        {leading}
        <input className="w-full bg-transparent text-sm text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)]/70 focus:outline-none" {...rest} />
        {trailing}
      </div>
    </FieldWrap>
  );
}

export interface TextAreaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string; helperText?: string; error?: boolean;
}
export function TextArea({ label, helperText, error, className, ...rest }: TextAreaProps) {
  return (
    <FieldWrap label={label} helperText={helperText} error={error} className={className}>
      <textarea className={`w-full rounded-[12px] border p-3 bg-[var(--md-sys-color-surface)] text-sm text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)]/70 focus:outline-none focus:border-[var(--md-sys-color-primary)] focus:ring-1 focus:ring-[var(--md-sys-color-primary)] resize-y ${borderCls(error)}`} {...rest} />
    </FieldWrap>
  );
}

export interface SelectFieldProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string; options: Array<{ value: string; label: string }>;
}
export function SelectField({ label, options, className, ...rest }: SelectFieldProps) {
  return (
    <FieldWrap label={label} className={className}>
      <select className="h-11 w-full rounded-[12px] border border-[var(--md-sys-color-outline)] bg-[var(--md-sys-color-surface)] px-3 text-sm text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)] focus:ring-1 focus:ring-[var(--md-sys-color-primary)]" {...rest}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </FieldWrap>
  );
}
