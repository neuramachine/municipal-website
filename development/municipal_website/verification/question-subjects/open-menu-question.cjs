// Follow the same subject selector as a reader, including repeat visits.
module.exports = async function openMenuQuestion(menu, id) {
  const question = menu.locator('[data-menu-id="' + id + '"]');
  await question.waitFor({state:'attached'});
  if (!await menu.evaluate(node => node.open)) await menu.locator('summary').click();
  if (!await question.isVisible()) {
    const back = menu.locator('.pt-subject-back:visible');
    if (await back.count()) await back.click();
    const subject = await question.evaluate(node => node.closest('[data-subject]').dataset.subject);
    await menu.locator('button.pt-subject-choice[data-subject="' + subject + '"]').click();
  }
  await question.click();
};
