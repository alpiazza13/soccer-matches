import { useUser } from '../context/UserContext';

// Shows UserContext's token, so a test can see whether the user is signed in.
export function TokenProbe() {
  const { token, hideScores, isLoadingSettings } = useUser();
  return (
    <div>
      <div data-testid="token">{token ?? 'none'}</div>
      <div data-testid="hide-scores">{String(hideScores)}</div>
      <div data-testid="loading">{String(isLoadingSettings)}</div>
    </div>
  );
}
