import { Injectable, UnauthorizedException } from '@nestjs/common';
import { PassportStrategy } from '@nestjs/passport';
import { ExtractJwt, Strategy } from 'passport-jwt';
import { Role } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';
import { AuthenticatedUser } from '../common/decorators/current-user.decorator';

export interface JwtPayload {
  sub: string;
  tenantId: string;
  role: Role;
}

@Injectable()
export class JwtStrategy extends PassportStrategy(Strategy) {
  constructor(private readonly prisma: PrismaService) {
    super({
      jwtFromRequest: ExtractJwt.fromAuthHeaderAsBearerToken(),
      ignoreExpiration: false,
      secretOrKey: process.env.OPSTWIN_BRIDGE_SECRET!,
      algorithms: ['HS256'],
      issuer: 'opstwin-core',
      audience: 'opstwin-finance',
    });
  }

  async validate(payload: JwtPayload): Promise<AuthenticatedUser> {
    const membership = await this.prisma.membership.findUnique({
      where: {
        tenantId_userId: {
          tenantId: payload.tenantId,
          userId: payload.sub,
        },
      },
      include: {
        user: true,
        tenant: true,
      },
    });

    if (
      !membership ||
      membership.role !== payload.role ||
      !membership.isActive ||
      !membership.user.isActive ||
      !membership.tenant.isActive
    ) {
      throw new UnauthorizedException('Invalid or inactive tenant membership');
    }

    return {
      userId: membership.userId,
      tenantId: membership.tenantId,
      role: membership.role,
      email: membership.user.email,
      fullName: membership.user.fullName,
    };
  }
}
