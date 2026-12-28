import express, { type ErrorRequestHandler, type Express } from 'express';

// Answers the JSON parser's size-limit error; every other error goes on to Express's default handler.
const answerPayloadTooLarge: ErrorRequestHandler = (error: unknown, _req, res, next) => {
  if (error instanceof Error && 'type' in error && error.type === 'entity.too.large') {
    res.status(413).json({ error: 'Payload too large' });
    return;
  }
  next(error);
};

export function createApp(): Express {
  const app = express();
  app.use(express.json());
  app.use(answerPayloadTooLarge);
  return app;
}
