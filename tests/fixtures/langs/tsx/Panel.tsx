import React, { useState } from "react";
import type { Theme } from "./theme";

interface PanelProps {
  title: string;
  theme?: Theme;
}

/** Collapsible panel. */
export function Panel({ title }: PanelProps) {
  const [open, setOpen] = useState(false);
  return <section onClick={() => setOpen(!open)}>{title}</section>;
}

export const Badge = ({ text }: { text: string }) => <span>{text}</span>;

export default class Frame extends React.Component<PanelProps> {
  render() {
    return <div className="frame">{this.props.title}</div>;
  }
}
