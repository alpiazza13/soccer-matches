import { useUser } from '../context/UserContext';

// Shows UserContext's token, so a test can see whether the user is signed in.
export function TokenProbe() {
  const { token, hideScores, email, isLoadingSettings } = useUser();
  return (
    <div>
      <div data-testid="token">{token ?? 'none'}</div>
      <div data-testid="hide-scores">{String(hideScores)}</div>
      <div data-testid="loading">{String(isLoadingSettings)}</div>
      <div data-testid="email">{email ?? 'none'}</div>
    </div>
  );
}

// A button that flips the context's Hide Scores setting (PUT /users/settings).
export function HideScoresSwitch() {
  const { hideScores, setHideScores } = useUser();
  return <button onClick={() => setHideScores(!hideScores)}>switch hide scores</button>;
}
