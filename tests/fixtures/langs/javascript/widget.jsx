import React from "react";

// Card with a title.
export default function Card({ title }) {
  return <div className="card">{title}</div>;
}

export const Row = ({ children }) => <div className="row">{children}</div>;
