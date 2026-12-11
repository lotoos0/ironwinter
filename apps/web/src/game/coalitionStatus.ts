export function coalitionStatus(initial: number, surviving: number, withdrawn: boolean) {
  if (initial === 0) return 'battleUI.emptyFormation';
  if (surviving === 0) return 'battleUI.destroyed';
  return withdrawn ? 'battleUI.withdrawn' : 'battleUI.holding';
}
