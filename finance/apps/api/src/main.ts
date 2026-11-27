import { ValidationPipe } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import { NestExpressApplication } from '@nestjs/platform-express';
import helmet from 'helmet';
import { AppModule } from './app.module';

async function bootstrap() {
  if ((process.env.OPSTWIN_BRIDGE_SECRET?.length ?? 0) < 32) {
    throw new Error('Start the finance service using the OpsTwin launcher.');
  }

  const app = await NestFactory.create<NestExpressApplication>(AppModule, { bodyParser: false });
  app.use(helmet());
  app.useBodyParser('json', { limit: '8mb' });
  app.setGlobalPrefix('api/v1');
  app.useGlobalPipes(new ValidationPipe({ whitelist: true, forbidNonWhitelisted: true, transform: true }));
  app.enableShutdownHooks();
  await app.listen(Number(process.env.OPSTWIN_FINANCE_PORT ?? 8311), '127.0.0.1');
}

bootstrap();
