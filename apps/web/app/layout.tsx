import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'MerchantSave — conversations that resolve',
  description: 'A multilingual voice workspace for merchant support, Soundbox retention, and confirmed outcomes. Built with synthetic merchant accounts.',
  applicationName: 'MerchantSave',
  icons: {icon: '/icon.svg'},
};
export default function RootLayout({children}: Readonly<{children: React.ReactNode}>) {
  return <html lang="en"><body><a className="skip-link" href="#main-content">Skip to main content</a>{children}</body></html>;
}
