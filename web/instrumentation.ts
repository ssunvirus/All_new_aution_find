export async function register() {
  if (process.env.NEXT_RUNTIME === 'nodejs') {
    const { startCleanup } = await import('./lib/temp-jobs');
    startCleanup();
  }
}
