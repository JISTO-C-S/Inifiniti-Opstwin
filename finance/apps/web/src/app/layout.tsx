import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Infiniti OpsTwin | Finance & Approvals',
  description: 'Invoicing, expense management and approval workflows',
  icons: { icon: '/static/assets/infiniti-logo.jpg' },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans antialiased">{children}</body>
    </html>
  );
}
