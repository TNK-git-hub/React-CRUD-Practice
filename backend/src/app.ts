import express, { type ErrorRequestHandler, type Express } from 'express';

const answerInvalidJson: ErrorRequestHandler = (error: unknown, _req, res, next) => {
  if (error instanceof Error && 'type' in error && error.type === 'entity.parse.failed') {
    res.status(400).json({ error: 'Invalid JSON' });
    return;
  }
  next(error);
};

export function createApp(): Express {
  const app = express();
  app.use(express.json());
  app.use(answerInvalidJson);
  return app;
}
