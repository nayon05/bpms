import { Component, type ErrorInfo, type ReactNode } from "react";
import { Alert } from "./Alert";

interface State { error: Error | null }

/** Catches rendering errors of a screen so one broken page does not blank the whole app. */
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  override state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("UI error", error, info.componentStack);
  }

  override render(): ReactNode {
    if (this.state.error) {
      return (
        <Alert kind="error" title="This page could not be displayed">
          <p>Something went wrong while showing this page. Try another page or reload.</p>
          <button className="mt-2 underline" onClick={() => this.setState({ error: null })}>Try again</button>
        </Alert>
      );
    }
    return this.props.children;
  }
}
