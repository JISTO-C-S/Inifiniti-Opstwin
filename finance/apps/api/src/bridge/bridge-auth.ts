import { UnauthorizedException } from '@nestjs/common';
import { timingSafeEqual } from 'node:crypto';

export function requireBridgeSecret(presented = '') {
  const secret = Buffer.from(process.env.OPSTWIN_BRIDGE_SECRET ?? '');
  const candidate = Buffer.from(presented);
  if (secret.length < 32 || secret.length !== candidate.length || !timingSafeEqual(secret, candidate)) {
    throw new UnauthorizedException();
  }
}
