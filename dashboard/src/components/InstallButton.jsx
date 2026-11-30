import { useState, useEffect } from 'react';

// הדפדפן עשוי לשלוח את האירוע לפני שהרכיב נטען, לכן מאזינים כבר בטעינת הקובץ
let savedPrompt = null;
window.addEventListener('beforeinstallprompt', e => {
  e.preventDefault();
  savedPrompt = e;
  window.dispatchEvent(new Event('install-available'));
});

export default function InstallButton() {
  const [prompt, setPrompt] = useState(savedPrompt);

  useEffect(() => {
    const available = () => setPrompt(savedPrompt);
    const installed = () => { savedPrompt = null; setPrompt(null); };
    available();
    window.addEventListener('install-available', available);
    window.addEventListener('appinstalled', installed);
    return () => {
      window.removeEventListener('install-available', available);
      window.removeEventListener('appinstalled', installed);
    };
  }, []);

  if (!prompt) return null;

  const install = async () => {
    // אפשר להשתמש בכל אירוע פעם אחת בלבד
    savedPrompt = null;
    setPrompt(null);
    await prompt.prompt();
  };

  return (
    <button onClick={install} title="התקנת המערכת כאפליקציה במחשב" style={{
      alignSelf: 'center', padding: '10px 20px', borderRadius: 10, border: 'none', cursor: 'pointer',
      background: '#1e2d3d', color: '#fff', fontSize: 13, fontWeight: 700, fontFamily: 'inherit',
    }}>
      ⬇ התקן אפליקציה
    </button>
  );
}
