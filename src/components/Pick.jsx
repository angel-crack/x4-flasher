import { Dropdown, Field, Option } from '@fluentui/react-components';

/** A dropdown from [[value, label]…]. '' is a value too (an "Automático"). */
export default function Pick({ label, value, options, onPick, placeholder, name, style, size }) {
  const now = value ?? '';
  const box = (
    <Dropdown size={size} style={{ minWidth: 0, ...style }} aria-label={label ? undefined : name} placeholder={placeholder}
      value={options.find(([v]) => v === now)?.[1] || ''} selectedOptions={[now]} onOptionSelect={(_, d) => onPick(d.optionValue)}>
      {options.map(([v, text]) => <Option key={v} value={v}>{text}</Option>)}
    </Dropdown>
  );
  return label ? <Field label={label} size={size}>{box}</Field> : box;
}
