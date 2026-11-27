import { Global, Injectable, Module, NotFoundException } from '@nestjs/common';
import { NotificationType } from '@prisma/client';
import { PrismaService } from '../prisma/prisma.service';

@Injectable()
export class NotificationsService {
  constructor(private readonly prisma: PrismaService) {}

  async create(params: {
    tenantId: string;
    recipientId: string;
    type: NotificationType;
    title: string;
    message: string;
    entityType?: string;
    entityId?: string;
  }) {
    return this.prisma.notification.create({
      data: {
        tenantId: params.tenantId,
        recipientId: params.recipientId,
        type: params.type,
        title: params.title,
        message: params.message,
        entityType: params.entityType,
        entityId: params.entityId,
      },
    });
  }

  async notifyMany(
    params: {
      tenantId: string;
      recipientIds: string[];
      type: NotificationType;
      title: string;
      message: string;
      entityType?: string;
      entityId?: string;
    },
  ) {
    const uniqueRecipients = [...new Set(params.recipientIds)];
    if (uniqueRecipients.length === 0) return { count: 0 };

    return this.prisma.notification.createMany({
      data: uniqueRecipients.map((recipientId) => ({
        tenantId: params.tenantId,
        recipientId,
        type: params.type,
        title: params.title,
        message: params.message,
        entityType: params.entityType,
        entityId: params.entityId,
      })),
    });
  }

  async listForUser(
    tenantId: string,
    userId: string,
    unreadOnly = false,
    page = 1,
    limit = 20,
  ) {
    const where = {
      tenantId,
      recipientId: userId,
      ...(unreadOnly ? { isRead: false } : {}),
    };

    const [items, total, unreadCount] = await Promise.all([
      this.prisma.notification.findMany({
        where,
        orderBy: { createdAt: 'desc' },
        skip: (page - 1) * limit,
        take: limit,
      }),
      this.prisma.notification.count({ where }),
      this.prisma.notification.count({
        where: { tenantId, recipientId: userId, isRead: false },
      }),
    ]);

    return {
      items,
      unreadCount,
      meta: { total, page, limit, totalPages: Math.ceil(total / limit) },
    };
  }

  async markRead(tenantId: string, userId: string, notificationId: string) {
    const existing = await this.prisma.notification.findFirst({
      where: { id: notificationId, tenantId, recipientId: userId },
    });
    if (!existing) {
      throw new NotFoundException('Notification not found');
    }

    return this.prisma.notification.update({
      where: { id: existing.id },
      data: { isRead: true, readAt: new Date() },
    });
  }

  async markAllRead(tenantId: string, userId: string) {
    return this.prisma.notification.updateMany({
      where: { tenantId, recipientId: userId, isRead: false },
      data: { isRead: true, readAt: new Date() },
    });
  }
}
